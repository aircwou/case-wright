"""Encryption of secrets stored in the database (AI provider keys, TOTP secrets).

AES-256-GCM with a key derived from CASEWRIGHT_SECRET by scrypt, using a random salt kept in the
database. `context` is authenticated but not stored: a value only decrypts with the same context,
so a ciphertext cannot be moved to another row (or its provider address swapped).
Losing or changing CASEWRIGHT_SECRET makes stored values unreadable; they must be entered again.
"""
import base64
import os
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .. import config
from . import db

_SALT_KEY = "_kdf_salt"
_cache: dict[tuple[str, str], bytes] = {}
db.on_reset(_cache.clear)


class SecretError(Exception):
    """A stored secret cannot be decrypted."""


def _salt() -> str:
    row = db.q1("SELECT value FROM settings WHERE key=?", (_SALT_KEY,))
    if not row:
        db.ex("INSERT INTO settings (key,value,updated_at) VALUES (?,?,?) ON CONFLICT (key) DO NOTHING",
              (_SALT_KEY, base64.b64encode(os.urandom(16)).decode(), time.time()))
        row = db.q1("SELECT value FROM settings WHERE key=?", (_SALT_KEY,))
    return row["value"]


def _key() -> bytes:
    cache_key = (config.SECRET, _salt())
    if cache_key not in _cache:
        kdf = Scrypt(salt=base64.b64decode(cache_key[1]), length=32, n=2 ** 14, r=8, p=1)
        _cache[cache_key] = kdf.derive(config.SECRET.encode())
    return _cache[cache_key]


def encrypt(plaintext: str, context: str) -> str:
    nonce = os.urandom(12)
    sealed = AESGCM(_key()).encrypt(nonce, plaintext.encode(), context.encode())
    return "v1:" + base64.b64encode(nonce + sealed).decode()


def decrypt(token: str, context: str) -> str:
    try:
        version, body = token.split(":", 1)
        if version != "v1":
            raise ValueError
        raw = base64.b64decode(body, validate=True)
        return AESGCM(_key()).decrypt(raw[:12], raw[12:], context.encode()).decode()
    except (ValueError, InvalidTag):
        raise SecretError("A stored secret can't be read. If CASEWRIGHT_SECRET changed, enter the value again.")
