import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import re
from typing import Any, Dict, Optional, Tuple

from app.config import settings

try:
    from cryptography.fernet import Fernet  # type: ignore

    _HAS_CRYPTO = True
except Exception:
    _HAS_CRYPTO = False

_PBKDF2_ITERATIONS = 310_000


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def validate_password_policy(password: str) -> Optional[str]:
    """Returns an error message if password violates enterprise policy, else None."""
    if not password or len(password) < 8:
        return "密码长度不能少于 8 位"
    if len(password) > 128:
        return "密码长度不能超过 128 位"
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "密码必须同时包含英文字母与数字"
    return None


def hash_password(password: str) -> str:
    """Pure-Python PBKDF2-HMAC-SHA256 salted password hashing (OWASP compliant)."""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${_b64url_encode(salt)}${_b64url_encode(dk)}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification against PBKDF2-HMAC-SHA256 hash."""
    if not password or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iterations = int(parts[1])
        salt = _b64url_decode(parts[2])
        expected_dk = _b64url_decode(parts[3])
    except Exception:
        return False
    actual_dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual_dk, expected_dk)


def _jwt_signing_key() -> bytes:
    return hashlib.sha256(f"lg-jwt-v1:{settings.app_secret_key}".encode("utf-8")).digest()


def create_access_token(
    *,
    user_id: str,
    username: str,
    role: str,
    token_version: int,
    expires_minutes: Optional[int] = None,
) -> Tuple[str, int]:
    """Issues a standard HS256 JWT carrying user ID, role, and revocation token_version."""
    ttl_min = expires_minutes or settings.auth_token_expire_minutes
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=ttl_min)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user_id,
        "uname": username,
        "role": role,
        "ver": int(token_version),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    h_seg = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_seg = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_seg}.{p_seg}".encode("ascii")
    sig = hmac.new(_jwt_signing_key(), signing_input, hashlib.sha256).digest()
    token = f"{h_seg}.{p_seg}.{_b64url_encode(sig)}"
    return token, ttl_min * 60


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    """Verifies HS256 JWT signature and expiration; returns payload dict or None."""
    if not token or token.count(".") != 2:
        return None
    h_seg, p_seg, s_seg = token.split(".")
    try:
        signing_input = f"{h_seg}.{p_seg}".encode("ascii")
        expected_sig = hmac.new(_jwt_signing_key(), signing_input, hashlib.sha256).digest()
        actual_sig = _b64url_decode(s_seg)
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        header = json.loads(_b64url_decode(h_seg).decode("utf-8"))
        if header.get("alg") != "HS256":
            return None
        payload = json.loads(_b64url_decode(p_seg).decode("utf-8"))
        exp = int(payload.get("exp", 0))
        if int(datetime.now(timezone.utc).timestamp()) >= exp:
            return None
        return payload
    except Exception:
        return None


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


def save_upload_file_limited(upload_file, dest_path, max_mb: Optional[int] = None) -> int:
    """
    Streams an uploaded FastAPI UploadFile to `dest_path` while enforcing a strict byte limit.
    Raises ValueError if the upload exceeds `max_mb` MB (cleaning up the partial file).
    """
    limit_mb = max(1, int(max_mb if max_mb is not None else settings.max_upload_mb))
    limit_bytes = limit_mb * 1024 * 1024
    total = 0
    chunk_size = 64 * 1024
    try:
        with dest_path.open("wb") as fp:
            while True:
                chunk = upload_file.file.read(chunk_size)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit_bytes:
                    raise ValueError(
                        f"上传文件体积超过上限（最大允许 {limit_mb} MB），请压缩或拆分文档后重试"
                    )
                fp.write(chunk)
    except Exception:
        try:
            dest_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise
    return total


def read_upload_bytes_limited(upload_file, max_mb: Optional[int] = None) -> bytes:
    """Reads an UploadFile into memory while enforcing `max_mb` MB byte limit."""
    limit_mb = max(1, int(max_mb if max_mb is not None else settings.max_upload_mb))
    limit_bytes = limit_mb * 1024 * 1024
    buf = bytearray()
    chunk_size = 64 * 1024
    while True:
        chunk = upload_file.file.read(chunk_size)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > limit_bytes:
            raise ValueError(
                f"上传文件体积超过上限（最大允许 {limit_mb} MB），请压缩或拆分文件后重试"
            )
    return bytes(buf)
