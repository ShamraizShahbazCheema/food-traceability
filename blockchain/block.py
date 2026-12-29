"""Transactions, the Merkle tree and blocks."""
import time

from .crypto import address_of, canonical, sha256, verify_signature

DIFFICULTY = 4  # a valid block hash must start with this many zeros
ZERO_HASH = "0" * 64


class Transaction:
    FIELDS = ("type", "sender", "public_key", "payload", "nonce", "timestamp")

    def __init__(self, type, sender, public_key, payload, nonce, timestamp, signature=""):
        self.type = type
        self.sender = sender
        self.public_key = public_key
        self.payload = payload
        self.nonce = nonce
        self.timestamp = timestamp
        self.signature = signature

    @classmethod
    def create(cls, wallet, type, payload, nonce, timestamp=None):
        tx = cls(type, wallet.address, wallet.public_key, payload, nonce,
                 int(time.time() if timestamp is None else timestamp))
        tx.signature = wallet.sign(tx.message())
        return tx

    def message(self):
        """The text that is signed: everything except the signature."""
        return canonical({f: getattr(self, f) for f in self.FIELDS})

    @property
    def tx_id(self):
        return sha256(self.message() + self.signature)

    def is_authentic(self):
        """The key belongs to the sender and it really signed this data."""
        return (self.sender == address_of(self.public_key)
                and verify_signature(self.public_key, self.message(), self.signature))

    def to_dict(self):
        data = {f: getattr(self, f) for f in self.FIELDS}
        data["signature"] = self.signature
        return data

    @classmethod
    def from_dict(cls, data):
        return cls(**data)


def merkle_root(tx_ids):
    """Hash the transaction ids in pairs until one hash is left."""
    if not tx_ids:
        return ZERO_HASH
    level = list(tx_ids)
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [sha256(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    return level[0]


class Block:
    def __init__(self, index, previous_hash, transactions, timestamp, miner,
                 nonce=0, merkle=None, hash=None):
        self.index = index
        self.previous_hash = previous_hash
        self.transactions = transactions
        self.timestamp = timestamp
        self.miner = miner
        self.nonce = nonce
        self.merkle = merkle or merkle_root([t.tx_id for t in transactions])
        self.hash = hash or self.compute_hash()

    def compute_hash(self):
        return sha256(f"{self.index}|{self.previous_hash}|{self.merkle}|"
                      f"{self.timestamp}|{self.miner}|{self.nonce}")

    def mine(self):
        """Proof of Work: change the nonce until the hash has enough zeros."""
        self.merkle = merkle_root([t.tx_id for t in self.transactions])
        self.nonce = 0
        self.hash = self.compute_hash()
        while not self.hash.startswith("0" * DIFFICULTY):
            self.nonce += 1
            self.hash = self.compute_hash()
        return self

    def to_dict(self):
        return {
            "index": self.index, "previous_hash": self.previous_hash,
            "timestamp": self.timestamp, "miner": self.miner, "nonce": self.nonce,
            "merkle": self.merkle, "hash": self.hash,
            "transactions": [t.to_dict() for t in self.transactions],
        }

    @classmethod
    def from_dict(cls, data):
        data = dict(data)
        data["transactions"] = [Transaction.from_dict(t) for t in data["transactions"]]
        return cls(**data)
