"""Creates the demo participants and products the first time the app runs."""
import time
from datetime import date, timedelta

DEMO_PASSWORD = "demo1234"
DAY = 86400

PEOPLE = [  # username, name, role, location
    ("farmer", "Green Valley Farm", "Farmer", "Multan"),
    ("processor", "PureMilk Foods", "Processor", "Lahore"),
    ("distributor", "ColdLine Logistics", "Distributor", "Lahore"),
    ("retailer", "City Mart", "Retailer", "Johar Town, Lahore"),
    ("inspector", "Quality Check Lab", "Inspector", "Lahore"),
]


def create_authority(chain, wallets):
    """The first block registers the Food Authority."""
    authority = wallets.create("authority", DEMO_PASSWORD)
    chain.send(authority, "INIT_AUTHORITY",
               {"name": "Food Authority (demo)", "location": "Lahore"},
               int(time.time()) - 13 * DAY)
    chain.mine(authority.address, int(time.time()) - 13 * DAY)
    return authority


def seed_demo(chain, wallets):
    start = int(time.time()) - 12 * DAY
    who = {"authority": create_authority(chain, wallets)}

    for username, name, role, location in PEOPLE:
        who[username] = wallets.create(username, DEMO_PASSWORD)
        chain.send(who["authority"], "REGISTER_PARTICIPANT", {
            "address": who[username].address, "name": name,
            "role": role, "location": location}, start)
    chain.mine(who["authority"].address, start)

    def day(n):
        return (date.today() + timedelta(days=n)).isoformat()

    def product(id, name, category, quantity, unit, origin, harvest, expiry, limit):
        return ("farmer", "CREATE_PRODUCT", {
            "product_id": id, "name": name, "category": category, "quantity": quantity,
            "unit": unit, "origin": origin, "harvest_date": day(harvest),
            "expiry_date": day(expiry), "max_temp_c": limit})

    def ship(by, id, to, vehicle):
        return (by, "SHIP", {"product_id": id, "to": who[to].address, "vehicle": vehicle})

    def receive(by, id, temperature, condition="Sealed, no damage"):
        return (by, "RECEIVE", {"product_id": id, "temperature_c": temperature,
                                "condition": condition})

    def inspect(id, result, certificate, remarks):
        return ("inspector", "INSPECT", {"product_id": id, "result": result,
                                         "certificate": certificate, "remarks": remarks})

    # Each inner list becomes one block, one day apart
    milk, mango, meat = "MILK-1001", "MANGO-2001", "CHKN-3001"
    days = [
        [product(milk, "Fresh Milk", "Dairy", 500, "litres", "Multan, Punjab", -11, 20, 6),
         product(mango, "Dried Mango Slices", "Fruit", 120, "kg", "Multan, Punjab", -11, 180, 30)],
        [ship("farmer", milk, "processor", "LES-4521"), ship("farmer", mango, "processor", "LES-4521")],
        [receive("processor", milk, 4), receive("processor", mango, 24)],
        [("processor", "PROCESS", {"product_id": milk, "process": "Pasteurised and bottled",
                                   "batch": "PM-778", "temperature_c": 4}),
         ("processor", "PROCESS", {"product_id": mango, "process": "Sliced, dried and packed",
                                   "batch": "DM-102", "temperature_c": 25})],
        [inspect(milk, "PASS", "QC-5501", "Bacteria count within the limit"),
         product(meat, "Frozen Chicken", "Meat", 200, "kg", "Multan, Punjab", -7, 60, -15)],
        [ship("processor", milk, "distributor", "LEB-9087"),
         ship("farmer", meat, "distributor", "LEB-3310")],
        [receive("distributor", milk, 5), receive("distributor", meat, -8, "Partly thawed")],
        [ship("distributor", milk, "retailer", "LEB-9087"),
         inspect(meat, "FAIL", "QC-5502", "Thawed during transport")],
        [receive("retailer", milk, 5),
         ("inspector", "RECALL", {"product_id": meat, "reason": "Cold chain broken, unsafe to eat"})],
        [("retailer", "SELL", {"product_id": milk, "outlet": "City Mart, Johar Town"})],
    ]
    for n, actions in enumerate(days, start=1):
        moment = start + n * DAY
        for i, (username, type, payload) in enumerate(actions):
            chain.send(who[username], type, payload, moment + i * 600)
        chain.mine(who[actions[0][0]].address, moment + 3600)
