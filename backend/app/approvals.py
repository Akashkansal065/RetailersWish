"""A second person says yes to large discounts, returns, stock corrections and price cuts.

A guarded route calls require() before it saves anything. Without an approval that
stops the request. To ask for one, the screen sends the same request here. It is tried
and taken back, so the server itself writes what the second person reads. After the yes
the screen sends the original request again, unchanged.
"""

import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from app import two_steps
from app.core import Caller, every_store, held_by, lock, needs
from app.db import act_as, transaction
from app.faults import visitor
from app.fields import Note, Username
from app.permissions import WHOLE_BUSINESS, without_tabs
from app.security import password_matches

router = APIRouter()

SAY_YES = "approvals.requests.edit"
HOURS = 24  # how long a request waits, and how long a yes can be used
MAX_FAILURES = 10  # wrong passwords for one login within 15 minutes, as when signing in


class Needed(HTTPException):
    """The action is fine, but someone else has to agree to it first."""

    def __init__(self, kind: str, target: UUID | None, text: str, fingerprint: bytes,
                 amount: int, store: UUID | None, covers: list[str], party: UUID | None = None):
        super().__init__(409, f"This needs an approval: {text}")
        self.kind, self.target, self.text, self.fingerprint = kind, target, text, fingerprint
        self.amount, self.store, self.covers, self.party = amount, store, covers, party


def tell(request: Request, error: Needed) -> JSONResponse:
    """The screen reads "approval" and offers to ask."""
    return JSONResponse(
        {"detail": error.detail,
         "approval": {"kind": error.kind, "target": error.target and str(error.target), "text": error.text}},
        error.status_code,
    )


# ---- For the guarded routes ----


GUARDED: dict[str, tuple[str, type[BaseModel], str | None, Callable]] = {}


def guarded(kind: str, permission: str, target: str | None = None):
    """Marks a route whose work may need an approval. target names the ID in its path."""
    def keep(work: Callable) -> Callable:
        GUARDED[kind] = (permission, work.__annotations__["body"], target, work)
        return work
    return keep


def mark(kind: str, target: UUID | None, body: Any) -> bytes:
    """The same for the same action, so that a yes cannot be used for another one."""
    if isinstance(body, BaseModel):
        body = body.model_dump(mode="json", exclude_unset=True)
    text = json.dumps([kind, target and str(target), body], sort_keys=True)
    return hashlib.sha256(text.encode()).digest()


ANSWER = (
    "(SELECT s.step FROM approval_steps s WHERE s.approval_id = a.id AND s.step <> 'used')"
)
USED = "EXISTS (SELECT FROM approval_steps s WHERE s.approval_id = a.id AND s.step = 'used')"
STATE = (
    f"CASE WHEN {USED} THEN 'used' WHEN {ANSWER} IN ('refused', 'withdrawn') THEN {ANSWER} "
    f"WHEN a.at < now() - interval '{HOURS} hours' THEN 'expired' "
    f"ELSE coalesce({ANSWER}, 'waiting') END"
)


def add_step(caller: Caller, approval_id: UUID, step: str, user: UUID | None = None, note: str = "") -> None:
    caller.db.execute(
        "INSERT INTO approval_steps (business_id, approval_id, step, user_id, note) VALUES (%s, %s, %s, %s, %s)",
        (caller.business_id, approval_id, step, user or caller.user_id, note),
    )


def require(
    caller: Caller, kind: str, body: BaseModel, text: str, amount: int = 0,
    target: UUID | None = None, store: UUID | None = None, party: UUID | None = None,
) -> None:
    """Go on only if this person may decide themselves, or someone agreed to exactly this."""
    if caller.can(SAY_YES):
        return
    fingerprint = mark(kind, target, body)
    lock(caller, f"approval:{fingerprint.hex()}")
    with every_store(caller):
        found = caller.db.execute(
            f"SELECT a.id FROM approvals a WHERE a.user_id = %s AND a.fingerprint = %s AND a.amount >= %s "
            f"AND {STATE} = 'approved' LIMIT 1", (caller.user_id, fingerprint, amount),
        ).fetchone()
    if not found:
        raise Needed(kind, target, text, fingerprint, amount, store or caller.store, [], party)
    add_step(caller, found["id"], "used")


def covered(caller: Caller, approval_id: UUID | None, user_id: UUID, at: datetime, fingerprint: bytes, amount: int) -> list[str]:
    """What a manager agreed to for a bill. The bill may arrive much later."""
    if not approval_id:
        return []
    lock(caller, f"approval:{fingerprint.hex()}")
    found = caller.db.execute(
        f"SELECT a.id, a.covers FROM approvals a WHERE a.id = %s AND a.user_id = %s AND a.fingerprint = %s "
        f"AND a.amount >= %s AND {ANSWER} = 'approved' AND NOT {USED} AND %s < a.at + %s",
        (approval_id, user_id, fingerprint, amount, at, timedelta(hours=HOURS)),
    ).fetchone()
    if not found:
        return []
    add_step(caller, found["id"], "used")
    return found["covers"]


# ---- Asking ----


Decide = Annotated[Caller, needs(SAY_YES)]


class Ask(BaseModel):
    id: UUID
    kind: str
    target: UUID | None = None
    body: dict
    note: Note = ""


def attempt(caller: Caller, ask: Ask) -> Needed:
    """Try the action and take it back, to learn what would need the approval."""
    if ask.kind not in GUARDED:
        raise HTTPException(422, "This cannot be approved")
    permission, model, target, work = GUARDED[ask.kind]
    if not caller.can(permission):
        raise HTTPException(403, "Your role does not allow this")
    if target and not ask.target:
        raise HTTPException(422, "Say what this is about")
    try:
        body = model.model_validate(ask.body)
    except ValidationError as error:
        raise RequestValidationError(error.errors()) from None
    store = caller.store
    try:
        with caller.db.transaction():
            work(body=body, caller=caller, **({target: ask.target} if target else {}))
    except Needed as needed:
        caller.store = store  # The database went back to it by itself.
        return needed
    raise HTTPException(409, "This does not need an approval any more. Save it again.")


def router_for_asking() -> APIRouter:
    """Made when every guarded route is known, because each of their permissions opens it."""
    asking = APIRouter()
    Asker = Annotated[Caller, needs(*sorted({permission for permission, *_ in GUARDED.values()}))]

    @asking.post("/api/approvals")
    def ask_for(body: Ask, caller: Asker):
        lock(caller, body.id)
        needed = attempt(caller, body)
        with every_store(caller):
            # Asking the same again, for example after a reload, finds the request that waits.
            old = caller.db.execute(
                f"SELECT a.id, {STATE} AS state FROM approvals a WHERE a.user_id = %s AND a.fingerprint = %s "
                f"AND a.amount >= %s AND a.covers @> %s AND {STATE} IN ('waiting', 'approved') ORDER BY a.at DESC LIMIT 1",
                (caller.user_id, needed.fingerprint, needed.amount, needed.covers),
            ).fetchone()
            if old:
                return {**old, "text": needed.text}
            if caller.db.execute("SELECT 1 FROM approvals WHERE id = %s", (body.id,)).fetchone():
                raise HTTPException(409, "Something different was already asked with this ID")
        caller.db.execute(
            "INSERT INTO approvals (id, business_id, store_id, kind, fingerprint, amount, covers, text, note, party_id, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (body.id, caller.business_id, needed.store, needed.kind, needed.fingerprint, needed.amount,
             needed.covers, needed.text, body.note, needed.party, caller.user_id),
        )
        return {"id": body.id, "state": "waiting", "text": needed.text}

    @asking.get("/api/approvals/{approval_id}")
    def answer(approval_id: UUID, caller: Asker):
        """The screen that asked looks here every few seconds."""
        return find(caller, approval_id, own=True)

    @asking.post("/api/approvals/{approval_id}/withdraw", status_code=204)
    def withdraw(approval_id: UUID, caller: Asker):
        lock(caller, approval_id)
        if find(caller, approval_id, own=True)["state"] == "waiting":
            add_step(caller, approval_id, "withdrawn")

    @asking.post("/api/approvals/{approval_id}/sign", status_code=204)
    def sign(approval_id: UUID, body: Signature, request: Request, caller: Asker):
        """The second person types their own username and password on the asking device."""
        asked = find(caller, approval_id, own=True)
        approver = check_signature(request, caller, body)
        with every_store(caller):
            role = caller.db.execute(
                "SELECT r.is_owner, r.permissions, u.store_id, x.left_out FROM users u "
                "JOIN roles r ON r.id = u.role_id JOIN subscription_rights x ON x.business_id = u.business_id WHERE u.id = %s", (approver,),
            ).fetchone()
        allowed = held_by(role) - (WHOLE_BUSINESS if role["store_id"] else frozenset())
        if SAY_YES not in without_tabs(allowed, role["left_out"]):
            raise HTTPException(403, "This person may not approve")
        if role["store_id"] and role["store_id"] != asked["store_id"]:
            raise HTTPException(403, "This person works for another store")
        settle(caller, asked, approver, "approved", "")

    return asking


def find(caller: Caller, approval_id: UUID, own: bool = False) -> dict:
    with every_store(caller):
        found = caller.db.execute(
            f"SELECT a.id, a.store_id, a.user_id, a.text, {STATE} AS state, "
            "  (SELECT s.note FROM approval_steps s WHERE s.approval_id = a.id AND s.step <> 'used') AS answer "
            "FROM approvals a WHERE a.id = %s AND (NOT %s OR a.user_id = %s) "
            "  AND (%s OR %s::uuid IS NULL OR a.store_id = %s)",
            (approval_id, own, caller.user_id, own, caller.home, caller.home),
        ).fetchone()
    if not found:
        raise HTTPException(404, "No such request")
    return found


# ---- Answering ----


class Signature(BaseModel):
    username: Username
    password: str
    code: two_steps.Code = ""  # from an authenticator app, for those who turned that on


def check_signature(request: Request, caller: Caller, body: Signature) -> UUID:
    """Counts wrong passwords together with those of the sign-in page. In a transaction of
    its own, because the refusal takes back everything in the caller's."""
    code = caller.db.execute("SELECT code FROM businesses").fetchone()["code"]
    who = (code, body.username)
    pool = request.app.state.pool
    with transaction(pool) as db:
        failures = db.execute(
            "SELECT count(*) AS n FROM login_failures WHERE code = %s AND username = %s "
            "AND at > now() - interval '15 minutes'", who,
        ).fetchone()["n"]
        found = db.execute("SELECT * FROM find_login(%s, %s)", who).fetchone()
    if failures >= MAX_FAILURES:
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.")
    if not password_matches(found and found["password_hash"], body.password):
        with transaction(pool) as db:
            db.execute("INSERT INTO login_failures (code, username) VALUES (%s, %s)", who)
            if found:
                act_as(db, found["business_id"], found["user_id"])
                db.execute(
                    "INSERT INTO sign_ins (business_id, user_id, ok, how, ip, device) VALUES (%s, %s, false, 'password', %s, %s)",
                    (found["business_id"], found["user_id"], *visitor(request)),
                )
        raise HTTPException(400, "The username or password is wrong")
    if found["state"] != "active":
        raise HTTPException(403, "This person's login is blocked")
    with transaction(pool) as db:
        stop = two_steps.check(db, found, body.code)
    if stop:  # With 401 the page would think that the one who asks is signed out.
        raise HTTPException(400 if stop[0] == 401 else stop[0], stop[1])
    return found["user_id"]


def settle(caller: Caller, asked: dict, user: UUID, step: str, note: str) -> None:
    if user == asked["user_id"]:
        raise HTTPException(403, "Nobody can approve their own request")
    lock(caller, asked["id"])
    state = find(caller, asked["id"])["state"]
    if state == step:
        return
    if state != "waiting":
        raise HTTPException(409, "This request was already answered, withdrawn, or is too old")
    add_step(caller, asked["id"], step, user, note)


class Decision(BaseModel):
    approve: bool
    note: Note = ""


@router.post("/api/approvals/{approval_id}/decide", status_code=204)
def decide(approval_id: UUID, body: Decision, caller: Decide):
    settle(caller, find(caller, approval_id), caller.user_id, "approved" if body.approve else "refused", body.note)


@router.get("/api/approvals")
def approvals(caller: Annotated[Caller, needs("approvals.requests.view")], waiting: bool = False):
    """What waits first, then the newest of the rest. Requests of every store that this
    person works in, whichever one the other screens show."""
    with every_store(caller):
        return caller.db.execute(
            f"SELECT a.id, a.kind, a.text, a.note, a.at, {STATE} AS state, u.name AS by, "
            "       a.user_id = %(me)s AS own, coalesce(t.name, '') AS store, "
            "       w.name AS answered_by, s.at AS answered_at, coalesce(s.note, '') AS answer "
            "FROM approvals a JOIN users u ON u.id = a.user_id LEFT JOIN stores t ON t.id = a.store_id "
            "LEFT JOIN approval_steps s ON s.approval_id = a.id AND s.step <> 'used' "
            "LEFT JOIN users w ON w.id = s.user_id "
            "WHERE (%(home)s::uuid IS NULL OR a.store_id = %(home)s) "
            f"  AND (NOT %(waiting)s OR ({STATE} = 'waiting' AND a.user_id <> %(me)s)) "
            f"ORDER BY {STATE} = 'waiting' DESC, a.at DESC LIMIT 300",
            {"me": caller.user_id, "home": caller.home, "waiting": waiting},
        ).fetchall()
