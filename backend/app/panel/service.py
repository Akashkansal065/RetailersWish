"""The keys of outside services, and how sign-up, trials and invoices work."""

import os
import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from app import billing, messages, razorpay, vault
from app.fields import Address, Email, Gstin, LoginEmail, LoginPhone, Name, Phone
from app.panel.core import Member, needs

router = APIRouter()

SeeKeys = Annotated[Member, needs("service.keys.view")]
EditKeys = Annotated[Member, needs("service.keys.edit")]


@router.get("/api/keys")
def keys(member: SeeKeys):
    """Never the keys themselves, not even for the owner. Only their last characters."""
    held = {row["name"]: row for row in member.db.execute(
        "SELECT k.name, k.hint, k.changed_at, u.name AS changed_by FROM service_keys k "
        "LEFT JOIN panel_users u ON u.id = k.changed_by")}
    home = os.environ.get("PUBLIC_URL", "https://your-address").rstrip("/")
    return {"ready": vault.ready(), "webhook": f"{home}/api/razorpay", "google_back": f"{home}/api/google/back",
            "groups": [
        {"id": group, "label": entry["label"], "about": entry["about"], "keys": [
            {"name": name, "label": label, "public": name in vault.PUBLIC, **{
                part: held[name][part] if name in held else None for part in ("hint", "changed_at", "changed_by")}}
            for name, label in entry["keys"].items()]}
        for group, entry in vault.KEYS.items()]}


class Key(BaseModel):
    value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def known(name: str) -> str:
    if name not in vault.NAMES:
        raise HTTPException(404, "No such key")
    return name


@router.put("/api/keys/{name}", status_code=204)
def set_key(name: str, body: Key, member: EditKeys):
    known(name)
    if name == "smtp.port" and not re.fullmatch(r"[1-9][0-9]{1,4}", body.value):
        raise HTTPException(422, "The port is a number, usually 587 or 465")
    # The start of Razorpay's key ID tells test keys from live ones.
    hint = body.value if name in vault.PUBLIC else f"…{body.value[-4:]}" if len(body.value) >= 12 else "…"
    member.db.execute(
        "INSERT INTO service_keys (name, value, hint, changed_by) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (name) DO UPDATE SET value = excluded.value, hint = excluded.hint, "
        "  changed_by = excluded.changed_by, changed_at = now()",
        (name, vault.encrypt(name, body.value), hint[:120], member.user_id))
    member.log("Changed a key", key=name)


@router.delete("/api/keys/{name}", status_code=204)
def delete_key(name: str, member: EditKeys):
    if not member.db.execute("DELETE FROM service_keys WHERE name = %s", (known(name),)).rowcount:
        raise HTTPException(404, "This key is not set")
    member.log("Deleted a key", key=name)


@router.post("/api/keys-check/razorpay")
def check_razorpay(member: EditKeys):
    """Ask Razorpay for one payment, which only works with the right keys."""
    held = razorpay.keys(member.db)
    if not held:
        raise HTTPException(409, "Save the key ID and the key secret first")
    try:
        razorpay.call(held, "GET", "payments?count=1")
    except razorpay.RazorpayProblem as problem:
        raise HTTPException(424, f"Razorpay did not accept the keys: {problem}") from None
    member.log("Checked the Razorpay keys")
    return {"mode": "test" if held[0].startswith("rzp_test_") else "live"}


class TestEmail(BaseModel):
    to: LoginEmail


class TestSms(BaseModel):
    to: LoginPhone


def send_test(member: Member, kind: str, to: str) -> None:
    """The same message that a shop's people get, with a code that opens nothing."""
    keys = messages.keys_for(member.db, kind)
    if not keys:
        raise HTTPException(409, "Save all of the keys above first")
    try:
        messages.send_code(kind, keys, to, "123456")
    except messages.NotSent as problem:
        raise HTTPException(424, f"It was not sent: {problem}") from None
    member.log("Sent a test message", by=kind)


@router.post("/api/keys-check/email", status_code=204)
def check_email(body: TestEmail, member: EditKeys):
    send_test(member, "email", body.to)


@router.post("/api/keys-check/sms", status_code=204)
def check_sms(body: TestSms, member: EditKeys):
    send_test(member, "phone", body.to)


@router.post("/api/keys-check/google", status_code=204)
def check_google(member: EditKeys):
    """Google refuses a made-up code either way, and says whether the client was at fault."""
    keys = messages.keys_for(member.db, "google")
    if not keys:
        raise HTTPException(409, "Save the client ID and the client secret first")
    home = os.environ.get("PUBLIC_URL", "https://your-address").rstrip("/")
    try:
        _, answer = messages.google_tokens(
            keys, code="made-up", code_verifier="x" * 43, redirect_uri=f"{home}/api/google/back")
    except messages.NotSent as problem:
        raise HTTPException(424, f"Google could not be asked: {problem}") from None
    if answer.get("error") != "invalid_grant":
        raise HTTPException(424, f"Google did not accept the keys: {str(answer.get('error', 'no reason given'))[:100]}")
    member.log("Checked the Google keys")


class Settings(BaseModel):
    sign_up: Literal["open", "approval", "closed"]
    trial_days: Annotated[int, Field(ge=1, le=365)]
    trial_plan_id: UUID
    grace_days: Annotated[int, Field(ge=0, le=90)]
    support_phone: Phone
    support_email: Email
    privacy_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
    privacy_phone: Phone
    privacy_email: Email
    seller_name: Name
    seller_address: Address
    seller_gstin: Gstin | None
    gst_bp: Annotated[int, Field(ge=0, le=10000)]
    invoice_prefix: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z0-9]{1,4}$")]


@router.get("/api/settings")
def settings(member: Annotated[Member, needs("service.settings.view")]):
    row = billing.service(member.db)
    del row["only_row"]
    plans = member.db.execute("SELECT id, name FROM plans ORDER BY position, name").fetchall()
    return {"settings": row, "plans": plans}


@router.put("/api/settings", status_code=204)
def edit_settings(body: Settings, member: Annotated[Member, needs("service.settings.edit")]):
    old, values = billing.service(member.db), body.model_dump()
    if not billing.find_plan(member.db, body.trial_plan_id):
        raise HTTPException(404, "No such plan")
    member.db.execute(
        f"UPDATE service_settings SET {', '.join(f'{one} = %({one})s' for one in values)}", values)
    member.log("Changed the service's settings", **{
        key: [old[key], value] for key, value in values.items() if old[key] != value})
