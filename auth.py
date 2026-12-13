"""Mot de passe pour l'accès à distance. Depuis le PC lui-même, aucun mot de passe n'est demandé."""
import hashlib, hmac, json, secrets, time

import db

COOKIE = "cm_session"
MAX_AGE = 30 * 86400
_fails: dict[str, list[float]] = {}


def is_remote(request) -> bool:
    """Une requête venue du tunnel porte les en-têtes Cloudflare ; une requête du PC non."""
    h = request.headers
    if any(k in h for k in ("cf-connecting-ip", "cf-ray", "x-forwarded-for", "forwarded")):
        return True
    host = request.client.host if request.client else ""
    return host not in ("127.0.0.1", "::1", "localhost")


def has_password() -> bool:
    return bool(db.get_setting("pw_hash"))


def _hash(pw: str, salt: bytes) -> str:
    return hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32).hex()


def set_password(pw: str):
    salt = secrets.token_bytes(16)
    db.set_setting("pw_salt", salt.hex())
    db.set_setting("pw_hash", _hash(pw, salt))
    db.set_setting("pw_version", secrets.token_hex(4))  # invalide toutes les sessions ouvertes


def check_password(pw: str) -> bool:
    if not has_password():
        return False
    return hmac.compare_digest(_hash(pw, bytes.fromhex(db.get_setting("pw_salt"))), db.get_setting("pw_hash"))


def _secret() -> bytes:
    s = db.get_setting("session_secret")
    if not s:
        s = secrets.token_hex(32)
        db.set_setting("session_secret", s)
    return bytes.fromhex(s)


def make_token() -> str:
    body = json.dumps({"exp": int(time.time()) + MAX_AGE, "v": db.get_setting("pw_version")})
    sig = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()
    return body.encode().hex() + "." + sig


def valid_token(tok: str | None) -> bool:
    try:
        body_hex, sig = (tok or "").split(".")
        body = bytes.fromhex(body_hex)
        if not hmac.compare_digest(hmac.new(_secret(), body, hashlib.sha256).hexdigest(), sig):
            return False
        d = json.loads(body)
        return d["exp"] > time.time() and d["v"] == db.get_setting("pw_version") and has_password()
    except Exception:
        return False


def throttled(ip: str) -> bool:
    now = time.time()
    _fails[ip] = [t for t in _fails.get(ip, []) if now - t < 600]
    return len(_fails[ip]) >= 6


def fail(ip: str):
    _fails.setdefault(ip, []).append(time.time())
