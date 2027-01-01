import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from typing import Any

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app import config
from app.db.database import get_db
from app.db.models import RevokedToken, User


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


# Hachage securise du mot de passe (scrypt natif Python, aucune dependance externe fragile)
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt${_b64url_encode(salt)}${_b64url_encode(derived)}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3:
        return False
    try:
        salt = _b64url_decode(parts[1])
        expected = _b64url_decode(parts[2])
    except Exception:
        return False
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


# Generation d'un JWT HS256 conforme RFC 7519
def create_access_token(
    user_id: str,
    role: str,
    extra: dict[str, Any] | None = None,
    expires_hours: int | None = None,
) -> str:
    now = int(time.time())
    ttl = (expires_hours if expires_hours is not None else config.JWT_EXPIRE_HOURS) * 3600
    header = {"alg": "HS256", "typ": "JWT"}
    payload: dict[str, Any] = {
        "sub": user_id,
        "role": role,
        "iat": now,
        "exp": now + ttl,
    }
    if extra:
        payload.update(extra)
    payload["jti"] = secrets.token_urlsafe(16)

    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(config.JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> dict[str, Any]:
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise ValueError("Token JWT invalide.")
    h_b64, p_b64, s_b64 = parts
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    expected_sig = hmac.new(
        config.JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256
    ).digest()
    try:
        actual_sig = _b64url_decode(s_b64)
    except Exception as exc:
        raise ValueError("Signature JWT illisible.") from exc
    if not hmac.compare_digest(actual_sig, expected_sig):
        raise ValueError("Signature JWT invalide.")
    try:
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
    except Exception as exc:
        raise ValueError("Charge utile JWT invalide.") from exc
    if int(payload.get("exp", 0)) < int(time.time()):
        raise ValueError("Token JWT expiré.")
    return payload


_OAUTH_STATE_LOCK = threading.Lock()
_CONSUMED_OAUTH_STATES: dict[str, int] = {}
_MAX_CONSUMED_OAUTH_STATES = 2048


# Jeton d'etat signe (anti-CSRF) pour le flux GitHub OAuth
def create_oauth_state() -> str:
    nonce = secrets.token_urlsafe(16)
    ts = str(int(time.time()))
    raw = f"{nonce}.{ts}"
    sig = hmac.new(config.JWT_SECRET.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()[:24]
    return f"{raw}.{sig}"


def verify_oauth_state(state: str, max_age_seconds: int = 600) -> bool:
    if not isinstance(state, str):
        return False
    parts = state.split(".")
    if len(parts) != 3:
        return False
    nonce, ts_str, sig = parts
    raw = f"{nonce}.{ts_str}"
    try:
        raw_bytes = raw.encode("ascii")
    except UnicodeEncodeError:
        return False
    expected = hmac.new(config.JWT_SECRET.encode("utf-8"), raw_bytes, hashlib.sha256).hexdigest()[:24]
    if not hmac.compare_digest(sig, expected):
        return False
    try:
        ts = int(ts_str)
    except ValueError:
        return False
    now = int(time.time())
    return 0 <= (now - ts) <= max_age_seconds


def consume_oauth_state(state: str, max_age_seconds: int = 600) -> bool:
    """Verifie puis consomme de maniere atomique un state OAuth (usage unique anti-rejeu — A50)."""
    if not verify_oauth_state(state, max_age_seconds=max_age_seconds):
        return False
    now = int(time.time())
    with _OAUTH_STATE_LOCK:
        # Nettoie les entrees expirees
        expired_keys = [k for k, exp in _CONSUMED_OAUTH_STATES.items() if exp <= now]
        for k in expired_keys:
            _CONSUMED_OAUTH_STATES.pop(k, None)
        if state in _CONSUMED_OAUTH_STATES:
            return False
        if len(_CONSUMED_OAUTH_STATES) >= _MAX_CONSUMED_OAUTH_STATES:
            # Eviction des plus anciens par expiration
            oldest = sorted(_CONSUMED_OAUTH_STATES.items(), key=lambda kv: kv[1])[
                : _MAX_CONSUMED_OAUTH_STATES // 4
            ]
            for k, _ in oldest:
                _CONSUMED_OAUTH_STATES.pop(k, None)
        _CONSUMED_OAUTH_STATES[state] = now + max_age_seconds
    return True


def get_optional_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User | None:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    try:
        payload = decode_access_token(parts[1])
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    user = db.get(User, payload.get("sub"))
    if not user:
        raise HTTPException(status_code=401, detail="Utilisateur introuvable ou session expirée.")
    jti = payload.get("jti")
    if jti and db.get(RevokedToken, str(jti)):
        raise HTTPException(status_code=401, detail="Session révoquée.")
    return user


def require_user(user: User | None = Depends(get_optional_user)) -> User:
    if user is None:
        raise HTTPException(status_code=401, detail="Authentification requise.")
    return user


def require_teacher(user: User = Depends(require_user)) -> User:
    if user.role != "teacher":
        raise HTTPException(status_code=403, detail="Accès réservé aux enseignants.")
    return user
