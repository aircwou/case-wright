"""Time-based one-time codes (RFC 6238: HMAC-SHA-1, 6 digits, 30 seconds), standard library only."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

DIGITS = 6
PERIOD = 30
WINDOW = 1  # steps accepted either side of now, for clock differences
ISSUER = "Casewright"


def new_secret() -> str:
    """A random 160-bit secret in base32, as authenticator apps expect."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def code_at(secret: str, step: int) -> str:
    secret = secret.replace(" ", "").upper()
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    number = struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** DIGITS).zfill(DIGITS)


def verify(secret: str, code: str, last_step: int) -> int | None:
    """The time step `code` belongs to if it is valid now and newer than `last_step`, else None.
    The caller must store the returned step atomically so that a code works only once."""
    code = str(code or "").replace(" ", "")
    if len(code) != DIGITS or not (code.isascii() and code.isdigit()):
        return None
    now = int(time.time() // PERIOD)
    for step in range(now - WINDOW, now + WINDOW + 1):
        if hmac.compare_digest(code_at(secret, step), code) and step > (last_step or 0):
            return step
    return None


def uri(secret: str, email: str) -> str:
    """The otpauth:// address that authenticator apps import."""
    return (f"otpauth://totp/{ISSUER}:{quote(email, safe='@')}?secret={secret}&issuer={ISSUER}"
            f"&algorithm=SHA1&digits={DIGITS}&period={PERIOD}")
