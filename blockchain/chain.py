"""The chain: pending transactions, mining, validation, storage and sync."""
import copy
import json
import os
import threading
import time

from .block import DIFFICULTY, ZERO_HASH, Block, Transaction, merkle_root
from .contract import ContractError, TraceabilityContract


def check_chain(blocks):
    """Check every block from the start.

    Returns (problems, contract). problems maps a block index to a list of
    messages and is empty for a valid chain. contract is the resulting state.
    """
    problems, contract = {}, TraceabilityContract()
    for i, block in enumerate(blocks):
        found = []
        expected_previous = blocks[i - 1].hash if i else ZERO_HASH
        if block.index != i:
            found.append("The block number is wrong.")
        if block.previous_hash != expected_previous:
            found.append("The link to the previous block is broken.")
        if block.merkle != merkle_root([t.tx_id for t in block.transactions]):
            found.append("The Merkle root does not match: a transaction was changed.")
        if block.hash != block.compute_hash():
            found.append("The block hash does not match its contents.")
        if not block.hash.startswith("0" * DIFFICULTY):
            found.append("The Proof of Work is missing.")
        if not block.transactions:
            found.append("The block has no transactions.")
        if i and block.timestamp < blocks[i - 1].timestamp:
            found.append("The block is older than the one before it.")
        for tx in block.transactions:
            if not tx.is_authentic():
                found.append(f"Invalid signature on transaction {tx.tx_id[:12]}.")
            try:
                contract.execute(tx)
            except ContractError as error:
                found.append(f"Contract rule broken: {error}")
        if found:
            problems[i] = found
    return problems, contract


def blocks_from_json(data):
    """Raises ValueError when the data is not a list of blocks."""
    try:
        return [Block.from_dict(b) for b in data]
    except (TypeError, KeyError, AttributeError) as error:
        raise ValueError("The chain data is not readable.") from error


class Blockchain:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.blocks, self.pending = [], []
        self.contract = TraceabilityContract()  # state after the last block
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.blocks = blocks_from_json(data["blocks"])
            self.pending = [Transaction.from_dict(t) for t in data["pending"]]
            problems, self.contract = check_chain(self.blocks)
            if problems:
                raise ValueError(f"{path} was changed outside the system: {problems}")

    def save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        temporary = self.path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump({"blocks": [b.to_dict() for b in self.blocks],
                       "pending": [t.to_dict() for t in self.pending]}, f, indent=1)
        os.replace(temporary, self.path)

    def audit_file(self):
        """Check the copy saved on disk, so manual edits to it are caught."""
        try:
            with open(self.path, encoding="utf-8") as f:
                blocks = blocks_from_json(json.load(f)["blocks"])
        except (ValueError, KeyError, TypeError, OSError) as error:
            return [], {0: [f"The chain file cannot be read: {error}"]}
        return blocks, check_chain(blocks)[0]

    # ----------------------------------------------------------- transactions
    def pending_contract(self):
        """The state as it will be once the waiting transactions are mined."""
        contract = copy.deepcopy(self.contract)
        for tx in self.pending:
            contract.execute(tx)
        return contract

    def send(self, wallet, type, payload, timestamp=None):
        """Create, sign and submit a transaction."""
        with self.lock:
            nonce = self.pending_contract().nonces.get(wallet.address, 0)
            tx = Transaction.create(wallet, type, payload, nonce, timestamp)
            self.submit(tx)
            return tx

    def submit(self, tx):
        with self.lock:
            if not tx.is_authentic():
                raise ContractError("The signature is not valid.")
            self.pending_contract().execute(tx)
            self.pending.append(tx)
            self.save()

    # ----------------------------------------------------------------- mining
    def mine(self, miner, timestamp=None):
        with self.lock:
            if not self.pending:
                raise ContractError("There are no pending transactions to mine.")
            last = self.blocks[-1] if self.blocks else None
            now = int(time.time() if timestamp is None else timestamp)
            block = Block(len(self.blocks), last.hash if last else ZERO_HASH,
                          list(self.pending), max(now, last.timestamp if last else 0),
                          miner).mine()
            self.contract = self.pending_contract()
            self.blocks.append(block)
            self.pending = []
            self.save()
            return block

    # -------------------------------------------------------------- consensus
    def replace_with(self, blocks):
        """Longest chain rule: accept another chain if it is longer and valid."""
        with self.lock:
            if len(blocks) <= len(self.blocks):
                return False
            if self.blocks and blocks[0].hash != self.blocks[0].hash:
                return False  # a different network
            problems, contract = check_chain(blocks)
            if problems:
                return False
            old_pending = self.pending
            self.blocks, self.contract, self.pending = blocks, contract, []
            for tx in old_pending:  # keep waiting transactions that still fit
                try:
                    self.pending_contract().execute(tx)
                    self.pending.append(tx)
                except ContractError:
                    pass
            self.save()
            return True
