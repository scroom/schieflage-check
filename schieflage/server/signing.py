"""Ed25519 signatures: stations sign requests, the server signs receipts and seals."""

import base64
import os
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def load_or_create_key(folder):
    path = Path(folder) / "server.key"
    if not path.exists():
        content = Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400), "wb") as target:
            target.write(content)
    return serialization.load_pem_private_key(path.read_bytes(), None)


def public_text(private_key):
    raw = private_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def sign(private_key, message):
    return base64.b64encode(private_key.sign(message.encode())).decode()


def request_message(method, path, time, sha256):
    """What a station signs. Must match request() in app/src/connection.js."""
    return f"{method}\n{path}\n{time}\n{sha256}"


def is_valid(public_key, signature, message):
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True))
        key.verify(base64.b64decode(signature, validate=True), message.encode())
        return True
    except (InvalidSignature, ValueError):
        return False
