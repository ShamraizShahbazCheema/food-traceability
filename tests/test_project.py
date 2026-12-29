"""Run from the project folder with: python -m pytest"""
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402
from blockchain.block import merkle_root  # noqa: E402
from blockchain.chain import Blockchain, check_chain  # noqa: E402
from blockchain.contract import ContractError  # noqa: E402
from blockchain.crypto import Wallet, sha256  # noqa: E402
from seed import DEMO_PASSWORD  # noqa: E402


@pytest.fixture
def app(tmp_path):
    return create_app(str(tmp_path / "node"))


@pytest.fixture
def who(app):
    return {u: app.wallets.unlock(u, DEMO_PASSWORD) for u in app.wallets.accounts}


def product(product_id="RICE-1", **changes):
    return {"product_id": product_id, "name": "Rice", "category": "Grain", "quantity": 10,
            "unit": "kg", "origin": "Okara", "harvest_date": "2026-01-01",
            "expiry_date": "2099-01-01", "max_temp_c": 30, **changes}


def login(app, username):
    client = app.test_client()
    client.post("/login", data={"username": username, "password": DEMO_PASSWORD})
    return client


# ------------------------------------------------------------------ blockchain
def test_demo_chain_is_valid(app):
    assert len(app.chain.blocks) == 12
    assert check_chain(app.chain.blocks)[0] == {}


def test_merkle_root():
    a, b, c = "a", "b", "c"
    assert merkle_root([a]) == a
    assert merkle_root([a, b, c]) == sha256(sha256(a + b) + sha256(c + c))


def test_edited_record_is_detected(app):
    blocks = copy.deepcopy(app.chain.blocks)
    blocks[2].transactions[0].payload["origin"] = "Fake"
    problems = check_chain(blocks)[0]
    assert any("Merkle" in m for m in problems[2])
    assert any("signature" in m for m in problems[2])


def test_mining_again_breaks_the_link(app):
    blocks = copy.deepcopy(app.chain.blocks)
    blocks[2].transactions[0].payload["origin"] = "Fake"
    blocks[2].mine()
    problems = check_chain(blocks)[0]
    assert any("signature" in m for m in problems[2])
    assert any("link" in m for m in problems[3])


def test_edited_file_is_detected(app):
    with open(app.chain.path, encoding="utf-8") as f:
        content = f.read()
    with open(app.chain.path, "w", encoding="utf-8") as f:
        f.write(content.replace("Fresh Milk", "Fake Milk"))
    assert app.chain.audit_file()[1]
    with pytest.raises(ValueError):
        Blockchain(app.chain.path)


def test_chain_survives_restart(app):
    again = Blockchain(app.chain.path)
    assert again.blocks[-1].hash == app.chain.blocks[-1].hash
    assert again.contract.products == app.chain.contract.products


def test_replayed_transaction_is_rejected(app):
    with pytest.raises(ContractError, match="nonce"):
        app.chain.submit(app.chain.blocks[2].transactions[0])


def test_longest_chain_rule(app, who, tmp_path):
    other = Blockchain(str(tmp_path / "other" / "chain.json"))
    assert other.replace_with(copy.deepcopy(app.chain.blocks))
    app.chain.send(who["farmer"], "CREATE_PRODUCT", product())
    app.chain.mine(who["farmer"].address)
    assert not app.chain.replace_with(other.blocks)  # shorter
    bad = copy.deepcopy(app.chain.blocks)
    bad[-1].transactions[0].payload["name"] = "Fake"
    assert not other.replace_with(bad)               # longer but invalid
    assert other.replace_with(app.chain.blocks)      # longer and valid


# -------------------------------------------------------------- contract rules
def test_full_journey(app, who):
    c = app.chain
    pid = {"product_id": "RICE-1"}
    arrival = {**pid, "temperature_c": 20, "condition": "Good"}
    c.send(who["farmer"], "CREATE_PRODUCT", product())
    c.send(who["farmer"], "SHIP", {**pid, "to": who["distributor"].address, "vehicle": "A1"})
    c.send(who["distributor"], "RECEIVE", arrival)
    c.send(who["distributor"], "SHIP", {**pid, "to": who["retailer"].address, "vehicle": "A1"})
    c.send(who["retailer"], "RECEIVE", arrival)
    with pytest.raises(ContractError, match="inspection"):
        c.send(who["retailer"], "SELL", {**pid, "outlet": "Shop"})
    c.send(who["inspector"], "INSPECT", {**pid, "result": "PASS", "certificate": "1", "remarks": "ok"})
    c.send(who["retailer"], "SELL", {**pid, "outlet": "Shop"})
    c.mine(who["retailer"].address)
    assert c.contract.products["RICE-1"]["status"] == "Sold"
    assert check_chain(c.blocks)[0] == {}


@pytest.mark.parametrize("sender, type, payload, message", [
    ("retailer", "CREATE_PRODUCT", product(), "Only a farmer"),
    ("farmer", "CREATE_PRODUCT", product("MILK-1001"), "already exists"),
    ("farmer", "CREATE_PRODUCT", product(expiry_date="2025-01-01"), "after the harvest"),
    ("farmer", "CREATE_PRODUCT", product(quantity=-5), "number"),
    ("farmer", "PROCESS", {"product_id": "MANGO-2001"}, "current custodian"),
    ("processor", "RECEIVE", {"product_id": "MANGO-2001"}, "not in transit"),
    ("processor", "SELL", {"product_id": "MANGO-2001"}, "Only a retailer"),
    ("farmer", "INSPECT", {"product_id": "MANGO-2001"}, "Only an inspector"),
    ("retailer", "RECALL", {"product_id": "MANGO-2001", "reason": "x"}, "Only the producer"),
    ("distributor", "SHIP", {"product_id": "CHKN-3001"}, "recalled"),
    ("farmer", "REGISTER_PARTICIPANT", {}, "Only the Food Authority"),
    ("farmer", "INIT_AUTHORITY", {}, "already exists"),
])
def test_forbidden_actions(app, who, sender, type, payload, message):
    with pytest.raises(ContractError, match=message):
        app.chain.send(who[sender], type, payload)
    assert app.chain.pending == []


def test_shipping_route_is_enforced(app, who):
    with pytest.raises(ContractError, match="cannot ship"):
        app.chain.send(who["processor"], "SHIP", {
            "product_id": "MANGO-2001", "to": who["retailer"].address, "vehicle": "A1"})


def test_unregistered_wallet_is_rejected(app):
    with pytest.raises(ContractError, match="not a registered"):
        app.chain.send(Wallet(), "CREATE_PRODUCT", product())


def test_expired_product_cannot_be_sold(app, who):
    c, pid = app.chain, {"product_id": "RICE-1"}
    arrival = {**pid, "temperature_c": 20, "condition": "Good"}
    c.send(who["farmer"], "CREATE_PRODUCT", product(expiry_date="2026-01-02"))
    c.send(who["inspector"], "INSPECT", {**pid, "result": "PASS", "certificate": "1", "remarks": "ok"})
    c.send(who["farmer"], "SHIP", {**pid, "to": who["distributor"].address, "vehicle": "A"})
    c.send(who["distributor"], "RECEIVE", arrival)
    c.send(who["distributor"], "SHIP", {**pid, "to": who["retailer"].address, "vehicle": "A"})
    c.send(who["retailer"], "RECEIVE", arrival)
    with pytest.raises(ContractError, match="expired"):
        c.send(who["retailer"], "SELL", {**pid, "outlet": "Shop"})


def test_safety_messages(app):
    contract = app.chain.contract
    levels = {k: contract.verdict(p)[0] for k, p in contract.products.items()}
    assert levels == {"MILK-1001": "good", "MANGO-2001": "warn", "CHKN-3001": "bad"}
    assert contract.products["CHKN-3001"]["breaches"] == 1


# --------------------------------------------------------------------- website
def test_public_pages_open(app):
    client = app.test_client()
    for path in ("/", "/trace/MILK-1001", "/qr/MILK-1001.svg", "/explorer", "/block/0", "/verify",
                 "/participants", "/login", "/api/chain", "/api/product/MILK-1001"):
        assert client.get(path).status_code == 200, path
    assert client.get("/trace/NOPE").status_code == 404
    assert b"Chain is valid" in client.get("/verify").data
    for test in ("edit", "remine"):
        assert b"Tampering detected" in client.get(f"/verify?test={test}").data


def test_login_is_needed_to_write(app):
    client = app.test_client()
    assert "/login" in client.post("/send/CREATE_PRODUCT", data=product()).location
    client.post("/login", data={"username": "farmer", "password": "wrong"})
    assert "/login" in client.get("/dashboard").location


def test_farmer_registers_and_mines_from_the_website(app):
    client = login(app, "farmer")
    assert client.get("/dashboard").status_code == 200
    client.post("/send/CREATE_PRODUCT", data=product())
    assert len(app.chain.pending) == 1
    client.post("/mine")
    assert "RICE-1" in app.chain.contract.products


def test_authority_adds_a_participant(app):
    data = {"name": "New Farm", "role": "Farmer", "location": "Okara",
            "username": "newfarm", "password": "longenough"}
    login(app, "farmer").post("/participants", data=data)
    assert "newfarm" not in app.wallets.accounts
    client = login(app, "authority")
    client.post("/participants", data=data)
    client.post("/mine")
    assert app.wallets.accounts["newfarm"]["address"] in app.chain.contract.participants
