"""Web application for the food traceability blockchain. Run: python app.py"""
import argparse
import copy
import json
import os
import re
import secrets
import urllib.request
from datetime import datetime
from functools import wraps

from flask import (Flask, Response, abort, flash, g, jsonify, redirect,
                   render_template, request, session, url_for)

from blockchain import qr
from blockchain.block import DIFFICULTY
from blockchain.chain import Blockchain, blocks_from_json, check_chain
from blockchain.contract import AUTHORITY, FARMER, ROLES, ROUTES, ContractError
from blockchain.wallets import WalletStore
from seed import seed_demo

# Form fields for each action: name, label, input type, extra
FORMS = {
    "CREATE_PRODUCT": ("Register product", [
        ("product_id", "Product id", "text", "e.g. RICE-4001"),
        ("name", "Product name", "text", ""), ("category", "Category", "text", "e.g. Grain"),
        ("quantity", "Quantity", "number", ""), ("unit", "Unit", "text", "e.g. kg"),
        ("origin", "Farm location", "text", ""), ("harvest_date", "Harvest date", "date", ""),
        ("expiry_date", "Expiry date", "date", ""),
        ("max_temp_c", "Highest safe temperature (°C)", "number", "")]),
    "PROCESS": ("Record processing", [
        ("process", "Process", "text", "e.g. Cleaned and packed"), ("batch", "Batch number", "text", ""),
        ("temperature_c", "Temperature (°C)", "number", ""), ("notes", "Notes (optional)", "text", "")]),
    "SHIP": ("Ship", [
        ("to", "Receiver", "receiver", ""), ("vehicle", "Vehicle number", "text", ""),
        ("notes", "Notes (optional)", "text", "")]),
    "RECEIVE": ("Receive", [
        ("temperature_c", "Temperature on arrival (°C)", "number", ""),
        ("condition", "Condition", "text", "e.g. Sealed, no damage")]),
    "LOG_CONDITION": ("Log temperature", [
        ("location", "Location", "text", ""), ("temperature_c", "Temperature (°C)", "number", ""),
        ("notes", "Notes (optional)", "text", "")]),
    "INSPECT": ("Inspect", [
        ("result", "Result", "result", ""), ("certificate", "Certificate number", "text", ""),
        ("remarks", "Remarks", "text", "")]),
    "SELL": ("Sell", [("outlet", "Outlet", "text", "")]),
    "RECALL": ("Recall", [("reason", "Reason", "text", "")]),
}


def fetch_chain(peer):
    with urllib.request.urlopen(peer.rstrip("/") + "/api/chain", timeout=5) as reply:
        return blocks_from_json(json.load(reply)["blocks"])


def create_app(data_dir="data", peers=(), demo=True):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=secrets.token_hex(32), SESSION_COOKIE_SAMESITE="Lax")
    chain = Blockchain(os.path.join(data_dir, "chain.json"))
    wallets = WalletStore(os.path.join(data_dir, "wallets.json"))
    unlocked = {}  # session token -> (username, wallet), kept in memory only

    def sync():
        """Ask every peer for its chain. Returns (updated, peers that failed)."""
        updated, failed = False, []
        for peer in peers:
            try:
                updated = chain.replace_with(fetch_chain(peer)) or updated
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                failed.append(peer)
        return updated, failed

    if peers:
        sync()
    elif not chain.blocks and demo:
        seed_demo(chain, wallets)
    app.chain, app.wallets, app.sync = chain, wallets, sync

    # ------------------------------------------------------------- templates
    @app.before_request
    def load_user():
        g.username, g.wallet = unlocked.get(session.get("token"), (None, None))
        g.contract = chain.pending_contract()
        g.me = g.contract.participants.get(g.wallet.address) if g.wallet else None

    @app.context_processor
    def helpers():
        def name_of(address):
            return g.contract.participants.get(address, {}).get("name", address[:12] + "…")
        return {"name_of": name_of, "forms": FORMS, "waiting": len(chain.pending),
                "blocks_total": len(chain.blocks), "difficulty": DIFFICULTY}

    @app.template_filter("when")
    def when(timestamp):
        return datetime.fromtimestamp(timestamp).strftime("%d %b %Y, %H:%M")

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.wallet:
                flash("Please log in first.", "bad")
                return redirect(url_for("login"))
            return view(*args, **kwargs)
        return wrapped

    # ---------------------------------------------------------- public pages
    @app.get("/")
    def home():
        products = list(g.contract.products.values())[::-1]
        return render_template("home.html", products=products,
                               verdict=g.contract.verdict)

    @app.get("/search")
    def search():
        product_id = request.args.get("id", "").strip().upper()
        if product_id in g.contract.products:
            return redirect(url_for("trace", product_id=product_id))
        flash(f"No product with the id “{product_id}”.", "bad")
        return redirect(url_for("home"))

    @app.get("/trace/<product_id>")
    def trace(product_id):
        product = g.contract.products.get(product_id) or abort(404)
        block_of = {t.tx_id: b.index for b in chain.blocks for t in b.transactions}
        return render_template("trace.html", p=product, block_of=block_of,
                               verdict=g.contract.verdict(product))

    @app.get("/qr/<product_id>.svg")
    def qr_code(product_id):
        if product_id not in g.contract.products:
            abort(404)
        try:
            image = qr.svg(url_for("trace", product_id=product_id, _external=True))
        except ValueError:
            abort(404)
        return Response(image, mimetype="image/svg+xml")

    @app.get("/explorer")
    def explorer():
        return render_template("explorer.html", blocks=chain.blocks[::-1], pending=chain.pending)

    @app.get("/block/<int:index>")
    def block(index):
        if index >= len(chain.blocks):
            abort(404)
        return render_template("block.html", b=chain.blocks[index])

    @app.get("/participants")
    def participants():
        return render_template("participants.html", people=g.contract.participants,
                               roles=ROLES, is_authority=bool(g.me and g.me["role"] == AUTHORITY))

    @app.get("/verify")
    def verify():
        """Check the saved chain, or a copy of it that was changed on purpose."""
        test = request.args.get("test")
        blocks, problems = chain.audit_file()
        changed = None
        if test in ("edit", "remine") and blocks and not problems:
            blocks = copy.deepcopy(blocks)
            # Falsify the origin of the first registered product
            changed = next((b for b in blocks for t in b.transactions
                            if t.type == "CREATE_PRODUCT"), None)
            if changed:
                tx = next(t for t in changed.transactions if t.type == "CREATE_PRODUCT")
                tx.payload["origin"] = "Fake Farm"
                if test == "remine":
                    changed.mine()
                problems = check_chain(blocks)[0]
        return render_template("verify.html", blocks=blocks, problems=problems,
                               test=test if changed else None, changed=changed)

    # --------------------------------------------------------------- account
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "").strip().lower()
            wallet = wallets.unlock(username, request.form.get("password", ""))
            if wallet:
                session["token"] = secrets.token_hex(16)
                unlocked[session["token"]] = (username, wallet)
                return redirect(url_for("dashboard"))
            flash("Wrong username or password.", "bad")
        return render_template("login.html", demo="farmer" in wallets.accounts)

    @app.post("/logout")
    def logout():
        unlocked.pop(session.pop("token", None), None)
        return redirect(url_for("home"))

    @app.get("/dashboard")
    @login_required
    def dashboard():
        items = [(p, g.contract.allowed_actions(g.wallet.address, p))
                 for p in list(g.contract.products.values())[::-1]]
        routes = ROUTES.get(g.me["role"], ()) if g.me else ()
        receivers = [(a, x) for a, x in g.contract.participants.items()
                     if x["role"] in routes and a != g.wallet.address]
        return render_template("dashboard.html", items=[i for i in items if i[1]],
                               receivers=receivers, can_create=bool(g.me and g.me["role"] == FARMER))

    # --------------------------------------------------------- transactions
    @app.post("/send/<action>")
    @login_required
    def send(action):
        if action not in FORMS:
            abort(404)
        payload = {}
        if action != "CREATE_PRODUCT":
            payload["product_id"] = request.form.get("product_id", "")
        try:
            for field, label, kind, _ in FORMS[action][1]:
                value = request.form.get(field, "").strip()
                if kind == "number":
                    try:
                        value = float(value)
                    except ValueError:
                        raise ContractError(f"{label} must be a number.")
                    value = int(value) if value.is_integer() else value
                payload[field] = value.upper() if field == "product_id" else value
            chain.send(g.wallet, action, payload)
            flash("Transaction signed and added. It becomes permanent when a block is mined.", "good")
        except ContractError as error:
            flash(f"Rejected by the contract: {error}", "bad")
        return redirect(url_for("dashboard"))

    @app.post("/participants")
    @login_required
    def add_participant():
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        payload = {f: request.form.get(f, "").strip() for f in ("name", "role", "location")}
        try:
            if not (g.me and g.me["role"] == AUTHORITY):
                raise ContractError("Only the Food Authority can register participants.")
            if not re.fullmatch(r"[a-z0-9_]{3,20}", username) or len(password) < 8:
                raise ValueError("Use 3 to 20 letters or digits for the username "
                                 "and at least 8 characters for the password.")
            if payload["role"] not in ROLES or not payload["name"] or not payload["location"]:
                raise ValueError("Fill in the name, role and location.")
            payload["address"] = wallets.create(username, password).address
            chain.send(g.wallet, "REGISTER_PARTICIPANT", payload)
            flash(f"{payload['name']} was added. Mine a block to make it permanent.", "good")
        except (ContractError, ValueError) as error:
            flash(str(error), "bad")
        return redirect(url_for("participants"))

    @app.post("/mine")
    @login_required
    def mine():
        try:
            new = chain.mine(g.wallet.address)
            flash(f"Block {new.index} mined after {new.nonce + 1:,} attempts.", "good")
        except ContractError as error:
            flash(str(error), "bad")
        return redirect(url_for("explorer"))

    # ------------------------------------------------------------------- API
    @app.get("/api/chain")
    def api_chain():
        return jsonify(length=len(chain.blocks), blocks=[b.to_dict() for b in chain.blocks])

    @app.get("/api/product/<product_id>")
    def api_product(product_id):
        product = chain.contract.products.get(product_id)
        return jsonify(product) if product else (jsonify(error="Product not found"), 404)

    @app.post("/sync")
    def sync_now():
        updated, failed = sync()
        if failed:
            flash("Could not reach: " + ", ".join(failed), "bad")
        flash("Copied a longer valid chain." if updated else
              "This node already has the longest chain." if peers else
              "This node has no peers. The README shows how to start a second node.", "good")
        return redirect(url_for("explorer"))

    @app.errorhandler(404)
    def not_found(_):
        return render_template("404.html"), 404

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Food traceability blockchain node")
    parser.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to open it on your Wi-Fi")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--data", default="data", help="folder for this node's files")
    parser.add_argument("--peers", nargs="*", default=[], help="addresses of other nodes")
    options = parser.parse_args()
    create_app(options.data, options.peers).run(options.host, options.port)
