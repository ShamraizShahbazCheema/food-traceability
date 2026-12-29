"""The food traceability smart contract.

These rules decide which transactions are allowed. Every node runs them on every
transaction, from the first block onwards, so the current state of each product
is always calculated from the chain and is never stored or edited separately.
"""
import re
from datetime import date, datetime, timezone

AUTHORITY, FARMER, PROCESSOR = "Food Authority", "Farmer", "Processor"
DISTRIBUTOR, RETAILER, INSPECTOR = "Distributor", "Retailer", "Inspector"
ROLES = (FARMER, PROCESSOR, DISTRIBUTOR, RETAILER, INSPECTOR)

# Who may ship to whom
ROUTES = {
    FARMER: (PROCESSOR, DISTRIBUTOR),
    PROCESSOR: (DISTRIBUTOR,),
    DISTRIBUTOR: (DISTRIBUTOR, RETAILER),
}

ACTIVE, IN_TRANSIT, SOLD = "In custody", "In transit", "Sold"
QUARANTINED, RECALLED = "Quarantined", "Recalled"


class ContractError(Exception):
    """The transaction breaks a rule and is rejected."""


def require(condition, message):
    if not condition:
        raise ContractError(message)


def text(payload, field, limit=200, optional=False):
    value = payload.get(field, "")
    require(isinstance(value, str) and len(value) <= limit, f"{field} is not valid.")
    require(optional or value.strip(), f"{field.replace('_', ' ').capitalize()} is required.")
    return value


def number(payload, field, low, high):
    value = payload.get(field)
    require(type(value) in (int, float) and low <= value <= high,
            f"{field.replace('_', ' ').capitalize()} must be a number from {low} to {high}.")
    return value


def iso_date(payload, field):
    try:
        return date.fromisoformat(text(payload, field, 10))
    except ValueError:
        raise ContractError(f"{field.replace('_', ' ').capitalize()} must be a valid date.")


class TraceabilityContract:
    def __init__(self):
        self.participants = {}  # address -> {name, role, location}
        self.products = {}      # product id -> current state and history
        self.nonces = {}        # address -> number of transactions sent

    # ---------------------------------------------------------------- execute
    def execute(self, tx):
        """Check one transaction and apply it. Raises ContractError if refused."""
        handler = getattr(self, "do_" + str(tx.type).lower(), None)
        require(handler, f"Unknown transaction type: {tx.type}")
        require(isinstance(tx.payload, dict), "Payload is not valid.")
        require(type(tx.timestamp) is int and 0 < tx.timestamp < 32503680000,
                "Timestamp is not valid.")
        require(type(tx.nonce) is int and tx.nonce == self.nonces.get(tx.sender, 0),
                "Wrong nonce: this transaction was already used or is out of order.")
        if tx.type != "INIT_AUTHORITY":
            require(tx.sender in self.participants, "The sender is not a registered participant.")
        handler(tx, tx.payload)
        self.nonces[tx.sender] = tx.nonce + 1

    # ---------------------------------------------------------------- helpers
    def role(self, address):
        return self.participants.get(address, {}).get("role")

    def _product(self, payload):
        product = self.products.get(text(payload, "product_id", 20))
        require(product, "Product not found.")
        return product

    def _held_product(self, tx):
        """The product, if the sender holds it now and it may still move."""
        product = self._product(tx.payload)
        require(product["custodian"] == tx.sender, "Only the current custodian can do this.")
        require(product["status"] == ACTIVE,
                f"Not allowed while the product is {product['status'].lower()}.")
        return product

    def _log(self, product, tx, title, details):
        product["history"].append({
            "type": tx.type, "title": title, "by": tx.sender, "timestamp": tx.timestamp,
            "tx_id": tx.tx_id, "details": {k: v for k, v in details.items() if v != ""},
        })

    def _temperature(self, product, payload):
        temperature = number(payload, "temperature_c", -60, 100)
        if temperature > product["max_temp_c"]:
            product["breaches"] += 1
        return f"{temperature} °C" + (
            f" (above the {product['max_temp_c']} °C limit)"
            if temperature > product["max_temp_c"] else "")

    # ----------------------------------------------------------- participants
    def do_init_authority(self, tx, p):
        require(not self.participants, "The authority already exists.")
        self.participants[tx.sender] = {
            "name": text(p, "name", 80), "role": AUTHORITY, "location": text(p, "location", 80)}

    def do_register_participant(self, tx, p):
        require(self.role(tx.sender) == AUTHORITY, "Only the Food Authority can register participants.")
        address = text(p, "address", 42)
        require(re.fullmatch(r"0x[0-9a-f]{40}", address), "Address is not valid.")
        require(address not in self.participants, "This address is already registered.")
        require(p.get("role") in ROLES, "Role is not valid.")
        self.participants[address] = {
            "name": text(p, "name", 80), "role": p["role"], "location": text(p, "location", 80)}

    # --------------------------------------------------------------- products
    def do_create_product(self, tx, p):
        require(self.role(tx.sender) == FARMER, "Only a farmer can register a product.")
        product_id = text(p, "product_id", 20)
        require(re.fullmatch(r"[A-Z0-9-]{4,20}", product_id),
                "Product id must be 4 to 20 capital letters, digits or dashes.")
        require(product_id not in self.products, "This product id already exists.")
        harvest, expiry = iso_date(p, "harvest_date"), iso_date(p, "expiry_date")
        require(expiry > harvest, "Expiry date must be after the harvest date.")
        product = {
            "id": product_id, "name": text(p, "name", 80), "category": text(p, "category", 40),
            "quantity": number(p, "quantity", 0.01, 1e9), "unit": text(p, "unit", 20),
            "origin": text(p, "origin", 120), "harvest_date": p["harvest_date"],
            "expiry_date": p["expiry_date"], "max_temp_c": number(p, "max_temp_c", -60, 60),
            "producer": tx.sender, "custodian": tx.sender, "next_custodian": None,
            "status": ACTIVE, "inspection": None, "breaches": 0, "history": [],
        }
        self.products[product_id] = product
        self._log(product, tx, "Registered at origin", {
            "Origin": product["origin"],
            "Quantity": f"{product['quantity']} {product['unit']}",
            "Harvest date": product["harvest_date"]})

    def do_process(self, tx, p):
        product = self._held_product(tx)
        require(self.role(tx.sender) == PROCESSOR, "Only a processor can record processing.")
        self._log(product, tx, "Processed", {
            "Process": text(p, "process", 120), "Batch": text(p, "batch", 40),
            "Temperature": self._temperature(product, p),
            "Notes": text(p, "notes", optional=True)})

    def do_log_condition(self, tx, p):
        product = self._product(p)
        require(product["custodian"] == tx.sender, "Only the current custodian can do this.")
        require(product["status"] in (ACTIVE, IN_TRANSIT, QUARANTINED),
                f"Not allowed while the product is {product['status'].lower()}.")
        self._log(product, tx, "Storage condition logged", {
            "Location": text(p, "location", 120),
            "Temperature": self._temperature(product, p),
            "Notes": text(p, "notes", optional=True)})

    def do_ship(self, tx, p):
        product = self._held_product(tx)
        receiver = text(p, "to", 42)
        require(receiver in self.participants and receiver != tx.sender, "Receiver not found.")
        sender_role, receiver_role = self.role(tx.sender), self.role(receiver)
        require(receiver_role in ROUTES.get(sender_role, ()),
                f"A {sender_role.lower()} cannot ship to a {receiver_role.lower()}.")
        product["status"], product["next_custodian"] = IN_TRANSIT, receiver
        self._log(product, tx, "Shipped", {
            "To": self.participants[receiver]["name"], "Vehicle": text(p, "vehicle", 40),
            "Notes": text(p, "notes", optional=True)})

    def do_receive(self, tx, p):
        product = self._product(p)
        require(product["status"] == IN_TRANSIT, "The product is not in transit.")
        require(product["next_custodian"] == tx.sender, "This shipment is for someone else.")
        sender = self.participants[product["custodian"]]["name"]
        product.update(status=ACTIVE, custodian=tx.sender, next_custodian=None)
        self._log(product, tx, "Received", {
            "From": sender, "Temperature": self._temperature(product, p),
            "Condition": text(p, "condition", 120)})

    def do_inspect(self, tx, p):
        require(self.role(tx.sender) == INSPECTOR, "Only an inspector can record an inspection.")
        product = self._product(p)
        require(product["status"] in (ACTIVE, QUARANTINED),
                f"Not allowed while the product is {product['status'].lower()}.")
        result = p.get("result")
        require(result in ("PASS", "FAIL"), "Result must be PASS or FAIL.")
        product["inspection"] = result
        product["status"] = ACTIVE if result == "PASS" else QUARANTINED
        self._log(product, tx, "Inspection " + ("passed" if result == "PASS" else "failed"), {
            "Certificate": text(p, "certificate", 40), "Remarks": text(p, "remarks")})

    def do_sell(self, tx, p):
        product = self._held_product(tx)
        require(self.role(tx.sender) == RETAILER, "Only a retailer can sell to consumers.")
        require(product["inspection"] == "PASS", "The product has not passed an inspection.")
        sold_on = datetime.fromtimestamp(tx.timestamp, timezone.utc).date()
        require(sold_on <= date.fromisoformat(product["expiry_date"]), "The product has expired.")
        product["status"] = SOLD
        self._log(product, tx, "Sold to consumers", {"Outlet": text(p, "outlet", 120)})

    def do_recall(self, tx, p):
        product = self._product(p)
        require(self.role(tx.sender) in (AUTHORITY, INSPECTOR) or product["producer"] == tx.sender,
                "Only the producer, an inspector or the Food Authority can recall a product.")
        require(product["status"] != RECALLED, "The product is already recalled.")
        product["status"], product["next_custodian"] = RECALLED, None
        self._log(product, tx, "Recalled", {"Reason": text(p, "reason")})

    # ---------------------------------------------------------------- reading
    def allowed_actions(self, address, product):
        """What this participant can do with this product now (for the forms)."""
        role, status = self.role(address), product["status"]
        holds, actions = product["custodian"] == address, []
        if status == IN_TRANSIT and product["next_custodian"] == address:
            actions.append("RECEIVE")
        if holds and status == ACTIVE:
            if role == PROCESSOR:
                actions.append("PROCESS")
            if role in ROUTES:
                actions.append("SHIP")
            if role == RETAILER:
                actions.append("SELL")
        if holds and status in (ACTIVE, IN_TRANSIT, QUARANTINED):
            actions.append("LOG_CONDITION")
        if role == INSPECTOR and status in (ACTIVE, QUARANTINED):
            actions.append("INSPECT")
        if status != RECALLED and (role in (AUTHORITY, INSPECTOR) or product["producer"] == address):
            actions.append("RECALL")
        return actions

    def verdict(self, product, today=None):
        """A plain answer for the consumer: (level, headline, reason)."""
        today = today or date.today()
        if product["status"] == RECALLED:
            return "bad", "Do not eat", "This product has been recalled."
        if product["status"] == QUARANTINED:
            return "bad", "Do not eat", "This product failed its latest inspection."
        if today > date.fromisoformat(product["expiry_date"]):
            return "bad", "Expired", f"It expired on {product['expiry_date']}."
        if product["breaches"]:
            return "warn", "Check before eating", (
                f"The temperature went over the {product['max_temp_c']} °C limit "
                f"{product['breaches']} time(s).")
        if product["inspection"] != "PASS":
            return "warn", "Not inspected yet", "No inspector has approved this product."
        return "good", "No problems recorded", (
            "It passed inspection and every recorded temperature was within the limit.")
