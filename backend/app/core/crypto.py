import base64
import hashlib
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


def _get_fernet() -> Fernet:
    raw_key = settings.WIZARD_ENCRYPTION_KEY.strip()
    if raw_key:
        try:
            return Fernet(raw_key.encode("utf-8"))
        except Exception:
            # Derive deterministic 32-byte Fernet key from arbitrary high-entropy secret string
            digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
            return Fernet(base64.urlsafe_b64encode(digest))

    # Development fallback derived from JWT_SECRET_KEY (production should set WIZARD_ENCRYPTION_KEY)
    digest = hashlib.sha256(f"gonpe-wizard:{settings.JWT_SECRET_KEY}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret_payload(payload: dict[str, Any]) -> str:
    serialized = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return _get_fernet().encrypt(serialized).decode("utf-8")


def decrypt_secret_payload(token: str | None) -> dict[str, Any]:
    if not token:
        return {}
    try:
        decrypted = _get_fernet().decrypt(token.encode("utf-8"))
        data = json.loads(decrypted.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (InvalidToken, ValueError, TypeError):
        return {}
