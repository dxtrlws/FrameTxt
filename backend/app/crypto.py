"""Encrypts secrets (Plex token, API keys) before they go in the database.

The key lives in /config/secret.key, created on first start with owner-only
permissions. Back it up with the database; without it stored secrets can't be
read and you would need to sign in to Plex again.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings


class SecretUnreadable(Exception):
    """The secret was written with a different key (e.g. secret.key was replaced)."""


def _load_or_create_key(path: Path) -> bytes:
    if path.exists():
        return path.read_bytes().strip()
    key = Fernet.generate_key()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key)
    return key


@lru_cache
def _fernet() -> Fernet:
    return Fernet(_load_or_create_key(get_settings().secret_key_path))


def encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise SecretUnreadable("Stored secret can't be decrypted with the current secret.key") from exc
