"""The shop's own accounts with outside services: Razorpay for its customers' payments,
WhatsApp for messages that go out by themselves, and the login for e-invoices."""

from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from app import gstn, razorpay, vault, whatsapp
from app.core import Caller, needs, update
from app.registrations import registrations

router = APIRouter()

See = Annotated[Caller, needs("business.connections.view")]
Edit = Annotated[Caller, needs("business.connections.edit")]

Template = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z0-9_]{0,512}$")]


class Messages(BaseModel):
    wa_language: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z]{2,3}(_[A-Z]{2})?$")] = None
    wa_bill: Template = None
    wa_due: Template = None
    wa_due_days: Annotated[int, Field(ge=2, le=60)] = None
    wa_refill: Template = None
    wa_statement: Template = None


@router.get("/api/connections")
def connections(caller: See):
    """Never the keys themselves, only which ones are there."""
    held = {row["name"]: row for row in caller.db.execute("SELECT name, hint, changed_at FROM shop_keys")}
    return {
        "services": [
            {"id": group, "label": entry["label"], "about": entry["about"], "keys": [
                {"name": name, "label": label, "hint": held[name]["hint"] if name in held else None}
                for name, label in entry["keys"].items()]}
            for group, entry in vault.SHOP_KEYS.items()
        ] + [
            # Each further GSTIN has a login of its own on the e-invoice portal.
            {"id": "einvoice", "gstin": one["gstin"], "label": f"{vault.SHOP_KEYS['einvoice']['label']} of {one['gstin']}",
             "about": f"For {', '.join(one['names'])}. {vault.SHOP_KEYS['einvoice']['about']}", "keys": [
                 {"name": f"{name}:{one['gstin']}", "label": label, "hint": held[key]["hint"] if (key := f"{name}:{one['gstin']}") in held else None}
                 for name, label in vault.SHOP_KEYS["einvoice"]["keys"].items()]}
            for one in registrations(caller) if not one["main"]
        ],
        "messages": caller.db.execute(
            "SELECT wa_language, wa_bill, wa_due, wa_due_days, wa_refill, wa_statement FROM businesses").fetchone(),
        "texts": whatsapp.TEXTS,
        "einvoice_ready": gstn.ready(caller.db),
        "sent": caller.db.execute(
            "SELECT kind, count(*) FILTER (WHERE problem = '') AS sent, count(*) FILTER (WHERE problem <> '') AS failed, "
            "  (array_agg(problem ORDER BY seq DESC) FILTER (WHERE problem <> ''))[1] AS problem FROM sent_messages "
            "WHERE at > now() - interval '30 days' GROUP BY kind ORDER BY kind").fetchall(),
    }


class Key(BaseModel):
    value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def known(caller: Caller, name: str) -> str:
    base, _, gstin = name.partition(":")
    if base not in vault.SHOP_NAMES or (gstin and (
            not base.startswith("einvoice.") or gstin not in [one["gstin"] for one in registrations(caller) if not one["main"]])):
        raise HTTPException(404, "There is no such key")
    return name


@router.put("/api/connections/keys/{name}", status_code=204)
def set_key(name: str, body: Key, caller: Edit):
    known(caller, name)
    try:
        sealed = vault.encrypt(vault.of_shop(caller.business_id, name), body.value)
    except vault.NoSecretsKey:
        raise HTTPException(409, "The service cannot keep keys yet. Please contact support.") from None
    hint = body.value if name.partition(":")[0] in vault.SHOP_PUBLIC else f"…{body.value[-4:]}" if len(body.value) >= 12 else "set"
    caller.db.execute(
        "INSERT INTO shop_keys (business_id, name, value, hint) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (business_id, name) DO UPDATE SET value = excluded.value, hint = excluded.hint, changed_at = now()",
        (caller.business_id, name, sealed, hint),
    )


@router.delete("/api/connections/keys/{name}", status_code=204)
def delete_key(name: str, caller: Edit):
    caller.db.execute("DELETE FROM shop_keys WHERE name = %s", (known(caller, name),))


@router.patch("/api/connections/messages", status_code=204)
def edit_messages(body: Messages, caller: Edit):
    update(caller, "businesses", caller.business_id, body)


@router.post("/api/connections/check/{service}")
def check(service: str, caller: Edit, gstin: str | None = None):
    """Ask the outside service for something small that only works with the right keys."""
    if service == "razorpay":
        held = vault.load_shop(caller.db, caller.business_id, "razorpay.key_id", "razorpay.key_secret")
        if not held:
            raise HTTPException(409, "Save both keys first")
        try:
            razorpay.call(held, "GET", "payments?count=1")
        except razorpay.RazorpayProblem as problem:
            raise HTTPException(424, f"Razorpay did not accept the keys: {problem}") from None
        return {"found": "Test keys: no real money moves" if held[0].startswith("rzp_test_") else "Live keys"}
    if service == "whatsapp":
        held = whatsapp.keys(caller)
        if not held:
            raise HTTPException(409, "Save both keys first")
        try:
            return {"found": whatsapp.number_of(held)}
        except whatsapp.NotSent as problem:
            raise HTTPException(424, f"WhatsApp did not accept the keys: {problem}") from None
    if service == "einvoice":
        try:
            gstn.sign_in(caller, gstin or caller.db.execute("SELECT gstin FROM businesses").fetchone()["gstin"])
        except gstn.Refused as problem:
            raise HTTPException(424, f"The e-invoice system did not accept the login: {problem}") from None
        return {"found": "The login works"}
    raise HTTPException(404, "There is no such service")
