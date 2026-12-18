from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import dataclass

import jwt

from .errors import Unauthorized


@dataclass(frozen=True, slots=True)
class Principal:
    player_id: str
    session_id: str
    role: str
    display_name: str


def new_id() -> str:
    return secrets.token_urlsafe(16)


def new_room_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


def digest_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_token(
    *, secret: str, ttl_seconds: int, player_id: str, session_id: str,
    role: str, display_name: str,
) -> str:
    now = int(time.time())
    payload = {
        "sub": player_id,
        "sid": session_id,
        "role": role,
        "name": display_name,
        "iat": now,
        "exp": now + ttl_seconds,
        "jti": secrets.token_urlsafe(12),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_token(token: str, secret: str) -> Principal:
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["sub", "sid", "role", "exp"]})
        player_id = payload.get("sub")
        session_id = payload.get("sid")
        role = payload.get("role")
        name = payload.get("name", "Gracz")
        if not all(isinstance(v, str) and v for v in (player_id, session_id, role, name)):
            raise ValueError("invalid claims")
        return Principal(player_id, session_id, role, name)
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise Unauthorized("Invalid or expired session token") from exc
