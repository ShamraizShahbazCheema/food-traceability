"""Local accounts. Each one is a private key encrypted with the user's password."""
import json
import os

from .crypto import Wallet


class WalletStore:
    def __init__(self, path):
        self.path = path
        self.accounts = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.accounts = json.load(f)

    def create(self, username, password):
        if username in self.accounts:
            raise ValueError("This username is taken.")
        wallet = Wallet()
        self.accounts[username] = {"address": wallet.address, "key": wallet.export(password)}
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.accounts, f, indent=1)
        return wallet

    def unlock(self, username, password):
        """Return the wallet, or None if the username or password is wrong."""
        account = self.accounts.get(username)
        if not account or not password:
            return None
        try:
            return Wallet.load(account["key"], password)
        except ValueError:
            return None
