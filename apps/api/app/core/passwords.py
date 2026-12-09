"""scrypt password hashing (stdlib only). Format: scrypt$N$r$p$salt_b64$hash_b64"""
import base64, hashlib, hmac, os, secrets

_N, _R, _P = 2 ** 14, 8, 1

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return "$".join(["scrypt", str(_N), str(_R), str(_P), base64.b64encode(salt).decode(), base64.b64encode(dk).decode()])

def verify_password(password: str, stored: str | None) -> bool:
    try:
        _, n, r, p, salt, dk = (stored or "").split("$")
        expected = base64.b64decode(dk)
        calc = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=len(expected))
        return hmac.compare_digest(calc, expected)
    except Exception:
        return False

DUMMY_HASH = hash_password(secrets.token_urlsafe(12))   # compared when the user doesn't exist (no user-enumeration by timing)
