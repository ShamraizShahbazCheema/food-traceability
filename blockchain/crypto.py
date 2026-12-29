"""Hashing, wallets and digital signatures."""
import hashlib
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical(data):
    """The same data must always give the same text, otherwise hashes differ."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def address_of(public_key_hex):
    """A wallet address is a shortened hash of the public key."""
    return "0x" + sha256(public_key_hex)[:40]


class Wallet:
    """An ECDSA key pair on the secp256k1 curve (the curve Bitcoin uses)."""

    def __init__(self, private_key=None):
        self._key = private_key or ec.generate_private_key(ec.SECP256K1())
        self.public_key = self._key.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.CompressedPoint,
        ).hex()
        self.address = address_of(self.public_key)

    def sign(self, message):
        return self._key.sign(message.encode("utf-8"), ec.ECDSA(hashes.SHA256())).hex()

    def export(self, password):
        """Return the private key as text, encrypted with the password."""
        return self._key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(password.encode("utf-8")),
        ).decode("ascii")

    @classmethod
    def load(cls, pem, password):
        """Raises ValueError when the password is wrong."""
        return cls(serialization.load_pem_private_key(
            pem.encode("ascii"), password.encode("utf-8")))


def verify_signature(public_key_hex, message, signature_hex):
    try:
        key = ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256K1(), bytes.fromhex(public_key_hex))
        key.verify(bytes.fromhex(signature_hex), message.encode("utf-8"),
                   ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False
