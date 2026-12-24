"""Who on the team is asking, what they may do, and a record of everything they change."""

import base64
import hashlib
import hmac
import json
import struct
import time
from dataclasses import dataclass, field
from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, HTTPException, Request
from psycopg import Connection

from app.db import transaction
from app.faults import visitor
from app.panel.permissions import ALL
from app.security import token_hash


@dataclass
class Member:
    db: Connection
    user_id: UUID
    name: str
    is_owner: bool
    permissions: frozenset[str]
    ip: str
    logged: bool = field(default=False)

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def log(self, action: str, shop: UUID | None = None, **details) -> None:
        """Every change has to call this, or it is undone. Never pass a password or a key."""
        self.db.execute(
            "INSERT INTO panel_log (user_id, action, shop, details, ip) VALUES (%s, %s, %s, %s, %s)",
            (self.user_id, action, shop, json.dumps(details, default=str), self.ip),
        )
        self.logged = True

    def looked(self, what: str, shop: UUID | None) -> None:
        """Opening the shops' data is written down as well, once an hour for the same thing."""
        self.db.execute(
            "INSERT INTO panel_log (user_id, action, shop, ip) SELECT %(user)s, %(action)s, %(shop)s, %(ip)s "
            "WHERE NOT EXISTS (SELECT FROM panel_log WHERE user_id = %(user)s AND action = %(action)s "
            "  AND shop IS NOT DISTINCT FROM %(shop)s::uuid AND at > now() - interval '1 hour')",
            {"user": self.user_id, "action": f"Looked at {what}", "shop": shop, "ip": self.ip})


def held_by(role: dict) -> frozenset[str]:
    return ALL if role["is_owner"] else ALL.intersection(role["permissions"])


def signed_in(request: Request, panel: Annotated[str | None, Cookie()] = None):
    if not panel:
        raise HTTPException(401, "Please sign in")
    with transaction(request.app.state.pool) as db:
        found = db.execute(
            "SELECT u.id, u.name, r.is_owner, r.permissions, s.last_seen < now() - interval '5 minutes' AS stale "
            "FROM panel_sessions s JOIN panel_users u ON u.id = s.user_id JOIN panel_roles r ON r.id = u.role_id "
            "WHERE s.token_hash = %s AND s.expires_at > now() AND u.active", (token_hash(panel),),
        ).fetchone()
        if not found:
            raise HTTPException(401, "Please sign in")
        if found["stale"]:
            db.execute("UPDATE panel_sessions SET last_seen = now() WHERE token_hash = %s", (token_hash(panel),))
        member = Member(db, found["id"], found["name"], found["is_owner"], held_by(found), visitor(request)[0])
        yield member
        if request.method != "GET" and not member.logged:
            raise RuntimeError(f"{request.method} {request.url.path} left nothing in the team's log")


SignedIn = Annotated[Member, Depends(signed_in, scope="function")]


def needs(*permissions: str):
    if not permissions or not ALL.issuperset(permissions):
        raise ValueError(f"{permissions} is not in app/panel/permissions.py")

    def check(member: SignedIn) -> Member:
        if not member.permissions.intersection(permissions):
            raise HTTPException(403, "Your role does not allow this")
        return member

    check.permissions = frozenset(permissions)
    return Depends(check, scope="function")


# ---- Codes from an authenticator app (RFC 6238) ----


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    start = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[start:start + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def matching_step(secret: str, code: str, after: int) -> int | None:
    """The time step of this code, allowing for a clock that is half a minute off. A code
    that was used before, or an older one, does not count."""
    now = int(time.time()) // 30
    typed = "".join(code.split())
    for step in (now, now - 1, now + 1):
        if step > after and hmac.compare_digest(code_at(secret, step).encode(), typed.encode()):
            return step
    return None
