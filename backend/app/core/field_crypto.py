"""
app/core/field_crypto.py
Encryption at rest for face and voice templates (biometric data).

`EncryptedJSON` is a drop-in SQLAlchemy column type: the app keeps reading and
writing plain Python lists, and the database only ever stores

    {"__enc__": "fernet-v1", "ct": "<Fernet token>"}

Fernet = AES-128-CBC + HMAC-SHA256 (authenticated), from the `cryptography`
package (already required by python-jose[cryptography]).

Keys
----
BIOMETRIC_ENCRYPTION_KEYS = comma-separated Fernet keys. The FIRST encrypts;
all are tried for decryption, so keys can be rotated: put the new key first,
run scripts/encrypt_biometrics.py, then drop the old key. Generate one with:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
In development an empty setting derives a key from JWT_SECRET_KEY (with a
warning). Production refuses to start without an explicit key (see config.py).

Compatibility
-------------
Rows written before encryption was enabled are plain JSON lists; they are
still read normally and become encrypted the next time they are saved (or all
at once with scripts/encrypt_biometrics.py).
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any, Optional

from sqlalchemy.types import JSON, TypeDecorator

MARKER = "__enc__"
VERSION = "fernet-v1"

_cipher = None          # cached MultiFernet, or False when encryption is unavailable
_status = "not initialised"


def _build_cipher():
    global _cipher, _status
    if _cipher is not None:
        return _cipher or None
    try:
        from cryptography.fernet import Fernet, MultiFernet
    except ImportError:
        _cipher = False
        _status = "DISABLED: the 'cryptography' package is not installed (pip install cryptography)"
        print(f"[Biometric encryption] {_status}. Face/voice templates are stored UNENCRYPTED.")
        return None

    from app.config import settings
    raw = [k.strip() for k in (settings.BIOMETRIC_ENCRYPTION_KEYS or "").split(",") if k.strip()]
    if raw:
        keys = [Fernet(k.encode()) for k in raw]
        _status = f"enabled ({len(keys)} key{'s' if len(keys) > 1 else ''})"
    else:
        derived = base64.urlsafe_b64encode(
            hashlib.sha256(b"skillproof-biometric-encryption:" + settings.JWT_SECRET_KEY.encode()).digest()
        )
        keys = [Fernet(derived)]
        _status = "enabled (development key derived from JWT_SECRET_KEY; set BIOMETRIC_ENCRYPTION_KEYS)"
        print(f"[Biometric encryption] {_status}")
    _cipher = MultiFernet(keys)
    return _cipher


def status() -> str:
    _build_cipher()
    return _status


def reset_for_tests() -> None:
    global _cipher, _status
    _cipher, _status = None, "not initialised"


def is_encrypted(value: Any) -> bool:
    return isinstance(value, dict) and value.get(MARKER) == VERSION and "ct" in value


def encrypt_value(value: Any) -> Any:
    """Plain JSON-able value -> encrypted envelope (unchanged if encryption is unavailable)."""
    if value is None or is_encrypted(value):
        return value
    cipher = _build_cipher()
    if cipher is None:
        return value
    token = cipher.encrypt(json.dumps(value, separators=(",", ":")).encode())
    return {MARKER: VERSION, "ct": token.decode()}


def decrypt_value(value: Any) -> Any:
    """Encrypted envelope -> plain value. Plain (legacy) values pass through."""
    if not is_encrypted(value):
        return value
    cipher = _build_cipher()
    if cipher is None:
        raise RuntimeError("Biometric data is encrypted but the 'cryptography' package is not installed.")
    return json.loads(cipher.decrypt(value["ct"].encode()))


class EncryptedJSON(TypeDecorator):
    """JSON column whose content is encrypted at rest."""

    impl = JSON
    cache_ok = True

    def process_bind_param(self, value: Optional[Any], dialect) -> Optional[Any]:
        return encrypt_value(value)

    def process_result_value(self, value: Optional[Any], dialect) -> Optional[Any]:
        return decrypt_value(value)
