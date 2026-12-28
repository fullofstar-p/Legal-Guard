import base64
import hashlib
import hmac
import json
import os
from typing import Dict

from app.config import settings

try:
    from cryptography.fernet import Fernet  # type: ignore

    _HAS_CRYPTO = True
except Exception:
    _HAS_CRYPTO = False


def _derive_fernet_key() -> bytes:
    digest = hashlib.sha256(settings.app_secret_key.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_mapping(mapping: Dict[str, str]) -> bytes:
    """Encrypt local desensitization entity mapping (AES via Fernet when available, else authenticated SHA256 stream)."""
    plaintext = json.dumps(mapping, ensure_ascii=False).encode("utf-8")
    if _HAS_CRYPTO:
        f = Fernet(_derive_fernet_key())
        return b"FRN1:" + f.encrypt(plaintext)

    # Pure-Python authenticated encryption fallback (no C-extension required)
    key = hashlib.sha256(settings.app_secret_key.encode("utf-8")).digest()
    nonce = os.urandom(16)
    stream = _keystream(key, nonce, len(plaintext))
    ciphertext = bytes(a ^ b for a, b in zip(plaintext, stream))
    tag = hmac.new(key, nonce + ciphertext, hashlib.sha256).digest()
    return b"PYE1:" + base64.b64encode(nonce + tag + ciphertext)


def decrypt_mapping(blob: bytes) -> Dict[str, str]:
    if not blob:
        return {}
    if blob.startswith(b"FRN1:") and _HAS_CRYPTO:
        f = Fernet(_derive_fernet_key())
        plaintext = f.decrypt(blob[5:])
        return json.loads(plaintext.decode("utf-8"))

    if blob.startswith(b"PYE1:"):
        raw = base64.b64decode(blob[5:])
        nonce, tag, ciphertext = raw[:16], raw[16:48], raw[48:]
        key = hashlib.sha256(settings.app_secret_key.encode("utf-8")).digest()
        expected = hmac.new(key, nonce + ciphertext, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected):
            raise ValueError("Desensitization vault integrity verification failed")
        stream = _keystream(key, nonce, len(ciphertext))
        plaintext = bytes(a ^ b for a, b in zip(ciphertext, stream))
        return json.loads(plaintext.decode("utf-8"))

    # Legacy plain JSON fallback if any
    return json.loads(blob.decode("utf-8"))
