"""Encryption for hidden details, claim answers and other sensitive columns (section 16).

Keys come from RECOVERY_ENCRYPTION_KEYS. The first key encrypts and every key is tried when
decrypting, so putting a new key first starts a rotation without breaking old values.
"""

from functools import lru_cache

from cryptography.fernet import Fernet, MultiFernet

from core.config import get_settings


@lru_cache
def _fernet() -> MultiFernet:
    keys = get_settings().recovery_encryption_keys.get_secret_value().split(",")
    return MultiFernet([Fernet(key.strip()) for key in keys if key.strip()])


def encrypt(text: str) -> bytes:
    return _fernet().encrypt(text.encode())


def decrypt(token: bytes) -> str:
    """Raises cryptography.fernet.InvalidToken if no key fits or the value was changed."""
    return _fernet().decrypt(token).decode()
