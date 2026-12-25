"""Every shop, its people, and what the team may do to them."""

import secrets
from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, StringConstraints

from app import billing
from app.admin import create_business
from app.core import today
from app.fields import Email, Name, Note, Password, Phone, ShopCode, Username
from app.panel.core import Member, needs
from app.security import hash_password
from app.staff import take_out
from app.two_steps import turn_off

router = APIRouter()

See = Annotated[Member, needs("shops.list.view")]
Edit = Annotated[Member, needs("shops.list.edit")]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]

SHOPS = (
    "SELECT b.id, b.code, b.name, b.gstin, b.state_code, b.created_at, s.state, s.reason, s.trial, s.ends_on, "
    "  s.contact_phone, s.contact_email, s.erase_on, p.name AS plan, p.id AS plan_id, "
    "  CASE WHEN s.state <> 'active' THEN s.state WHEN s.ends_on IS NULL THEN 'free' "
    "    WHEN subscription_over(s.ends_on) THEN 'ended' "
    "    WHEN s.ends_on < %(today)s THEN 'grace' WHEN s.trial THEN 'trial' ELSE 'paid' END AS standing "
    "FROM businesses b JOIN subscriptions s ON s.business_id = b.id JOIN plans p ON p.id = s.plan_id "
)


@router.get("/api/shops")
def shops(member: See):
    return member.db.execute(
        f"SELECT x.*, u.users, u.stores, u.items, u.bills, u.recent_bills, u.last_bill FROM ({SHOPS}) x "
        "JOIN shop_usage() u ON u.business_id = x.id ORDER BY x.created_at DESC", {"today": today()},
    ).fetchall()


def find(member: Member, shop: UUID) -> dict:
    row = member.db.execute(f"{SHOPS} WHERE b.id = %(id)s", {"today": today(), "id": shop}).fetchone()
    if not row:
        raise HTTPException(404, "No such shop")
    return row


@router.get("/api/shops/{shop}")
def one_shop(shop: UUID, member: See):
    row = find(member, shop)
    used = member.db.execute(
        "SELECT users, stores, items, bills, recent_bills, last_bill FROM shop_usage() WHERE business_id = %s",
        (shop,)).fetchone()
    owners = member.db.execute(
        "SELECT u.name, u.username FROM users u JOIN roles r ON r.id = u.role_id "
        "WHERE u.business_id = %s AND r.is_owner AND u.active ORDER BY u.created_at", (shop,)).fetchall()
    limits = member.db.execute(
        "SELECT max_users, max_stores FROM subscription_rights WHERE business_id = %s", (shop,)).fetchone()
    addons = [
        {key: one[key] for key in ("id", "name", "paid", "given")}
        for one in billing.held_addons(member.db, shop).values()]
    return {**row, **used, **limits, "owners": owners, "addons": addons}


@router.get("/api/overview")
def overview(member: See):
    """The numbers to look at in the morning. Each part needs the permission of its own tab."""
    db = member.db
    result = {"shops": db.execute(
        f"SELECT standing, count(*) AS shops FROM ({SHOPS}) x GROUP BY 1", {"today": today()}).fetchall()}
    result["ending"] = db.execute(
        f"SELECT id, name, code, plan, trial, ends_on, contact_phone FROM ({SHOPS}) x "
        "WHERE state = 'active' AND ends_on BETWEEN %(start)s AND %(end)s ORDER BY ends_on LIMIT 50",
        {"today": today(), "start": today() - timedelta(days=30), "end": today() + timedelta(days=7)},
    ).fetchall()
    result["new"] = db.execute(
        "SELECT count(*) AS n FROM businesses WHERE created_at > now() - interval '30 days'").fetchone()["n"]
    if member.can("money.payments.view"):
        result["received"] = db.execute(
            "SELECT coalesce(sum(amount), 0)::bigint AS n FROM plan_payments WHERE state = 'paid' "
            "AND paid_at >= date_trunc('month', now() AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE 'Asia/Kolkata'"
        ).fetchone()["n"]
    if member.can("support.questions.view"):
        result["questions"] = db.execute(
            "SELECT count(*) AS n FROM tickets WHERE state = 'open'").fetchone()["n"]
    if member.can("support.problems.view"):
        result["problems"] = db.execute(
            "SELECT count(DISTINCT kind) AS n FROM error_log WHERE solved_at IS NULL").fetchone()["n"]
    return result


class NewShop(BaseModel):
    name: Name
    code: ShopCode
    owner: Name
    username: Username
    password: Password
    contact_phone: Phone = ""
    contact_email: Email = ""


@router.post("/api/shops", status_code=201)
def add_shop(body: NewShop, member: Edit):
    """Starts with the usual trial. Someone who may change subscriptions can change that after."""
    try:
        shop = create_business(member.db, body.code, body.name, body.owner, body.username, body.password)
    except UniqueViolation:
        raise HTTPException(409, "This shop code is taken") from None
    member.db.execute("SELECT start_trial(%s, %s, %s)", (shop, body.contact_phone, body.contact_email))
    member.db.execute("UPDATE subscriptions SET state = 'active' WHERE business_id = %s", (shop,))
    member.db.execute("UPDATE users SET new_password_due = true WHERE business_id = %s", (shop,))
    member.log("Added a shop", shop, name=body.name, code=body.code)
    return {"id": shop}


class ShopEdit(BaseModel):
    name: Name
    contact_phone: Phone
    contact_email: Email


@router.patch("/api/shops/{shop}", status_code=204)
def edit_shop(shop: UUID, body: ShopEdit, member: Edit):
    old = find(member, shop)
    member.db.execute("UPDATE businesses SET name = %s WHERE id = %s", (body.name, shop))
    member.db.execute(
        "UPDATE subscriptions SET contact_phone = %s, contact_email = %s WHERE business_id = %s",
        (body.contact_phone, body.contact_email, shop))
    member.log("Changed a shop's details", shop, **{
        key: value for key, value in body.model_dump().items() if value != old[key]})


class Block(BaseModel):
    reason: Reason


def set_state(member: Member, shop: UUID, state: str, reason: str, action: str, before: set[str]) -> None:
    if find(member, shop)["state"] not in before:
        raise HTTPException(409, "Someone changed this shop just now. Reload the page.")
    member.db.execute(
        "UPDATE subscriptions SET state = %s, reason = %s WHERE business_id = %s", (state, reason, shop))
    member.log(action, shop, **({"reason": reason} if reason else {}))


@router.post("/api/shops/{shop}/block", status_code=204)
def block_shop(shop: UUID, body: Block, member: Annotated[Member, needs("shops.block.edit")]):
    set_state(member, shop, "blocked", body.reason, "Blocked a shop", {"active", "waiting"})


@router.post("/api/shops/{shop}/unblock", status_code=204)
def unblock_shop(shop: UUID, member: Annotated[Member, needs("shops.block.edit")]):
    """Also approves a shop that waits after signing up."""
    waiting = find(member, shop)["state"] == "waiting"
    if waiting:  # The trial starts when the shop can start.
        member.db.execute(
            "UPDATE subscriptions SET ends_on = %s::date + (SELECT trial_days FROM service_settings) - 1 "
            "WHERE business_id = %s AND trial", (today(), shop))
    set_state(member, shop, "active", "", "Approved a shop" if waiting else "Unblocked a shop",
              {"blocked", "waiting"})


@router.post("/api/shops/{shop}/close", status_code=204)
def close_shop(shop: UUID, body: Block, member: Annotated[Member, needs("shops.close.edit")]):
    """Nobody can sign in any more. All its data stays, and it can be opened again."""
    set_state(member, shop, "closed", body.reason, "Closed a shop", {"active", "waiting", "blocked"})
    member.db.execute("DELETE FROM sessions WHERE business_id = %s", (shop,))


@router.post("/api/shops/{shop}/reopen", status_code=204)
def reopen_shop(shop: UUID, member: Annotated[Member, needs("shops.close.edit")]):
    set_state(member, shop, "active", "", "Opened a closed shop again", {"closed"})
    member.db.execute("UPDATE subscriptions SET erase_on = NULL WHERE business_id = %s", (shop,))


class Erase(BaseModel):
    code: str  # typed again, because this cannot be undone once the day has come


@router.post("/api/shops/{shop}/erase")
def erase_shop(shop: UUID, body: Erase, member: Annotated[Member, needs("shops.close.edit")]):
    """The nightly job wipes the shop on that day. The Rules ask to keep data for a year first."""
    row = find(member, shop)
    if row["state"] != "closed":
        raise HTTPException(409, "Close the shop first")
    if body.code.strip().lower() != row["code"]:
        raise HTTPException(422, "This is not the shop's code")
    day = today() + timedelta(days=366)
    member.db.execute("UPDATE subscriptions SET erase_on = %s WHERE business_id = %s", (day, shop))
    member.log("Set a day to erase a shop", shop, day=day)
    return {"erase_on": day}


@router.delete("/api/shops/{shop}/erase", status_code=204)
def keep_shop(shop: UUID, member: Annotated[Member, needs("shops.close.edit")]):
    find(member, shop)
    member.db.execute("UPDATE subscriptions SET erase_on = NULL WHERE business_id = %s", (shop,))
    member.log("Will not erase a shop", shop)


class SubscriptionEdit(BaseModel):
    plan_id: UUID
    trial: bool
    ends_on: Annotated[date, Field(ge=date(2020, 1, 1), le=date(2100, 1, 1))] | None
    why: Note = ""


@router.patch("/api/shops/{shop}/subscription", status_code=204)
def edit_subscription(
    shop: UUID, body: SubscriptionEdit, member: Annotated[Member, needs("money.subscriptions.edit")],
):
    old = find(member, shop)
    plan = member.db.execute("SELECT name FROM plans WHERE id = %s", (body.plan_id,)).fetchone()
    if not plan:
        raise HTTPException(404, "No such plan")
    member.db.execute(
        "UPDATE subscriptions SET plan_id = %s, trial = %s, ends_on = %s WHERE business_id = %s",
        (body.plan_id, body.trial, body.ends_on, shop))
    member.log(
        "Changed a subscription", shop, plan=[old["plan"], plan["name"]],
        ends_on=[old["ends_on"], body.ends_on], trial=[old["trial"], body.trial], why=body.why)


class Given(BaseModel):
    given: Annotated[int, Field(ge=0, le=1000)]


@router.put("/api/shops/{shop}/addons/{addon}", status_code=204)
def give_addon(shop: UUID, addon: UUID, body: Given, member: Annotated[Member, needs("money.subscriptions.edit")]):
    """Free of charge. What the shop paid for stays as it is."""
    find(member, shop)
    db = member.db
    db.execute("SELECT 1 FROM subscriptions WHERE business_id = %s FOR UPDATE", (shop,))
    details = db.execute("SELECT name FROM addons WHERE id = %s", (addon,)).fetchone()
    if not details:
        raise HTTPException(404, "No such add-on")
    old = billing.held_addons(db, shop).get(addon, {"paid": 0, "given": 0})
    if not old["paid"] and not body.given:
        db.execute("DELETE FROM subscription_addons WHERE business_id = %s AND addon_id = %s", (shop, addon))
    else:
        db.execute(
            "INSERT INTO subscription_addons (business_id, addon_id, given) VALUES (%s, %s, %s) "
            "ON CONFLICT (business_id, addon_id) DO UPDATE SET given = excluded.given", (shop, addon, body.given))
    member.log("Gave an add-on", shop, name=details["name"], given=[old["given"], body.given])


# ---- Notes ----


@router.get("/api/shops/{shop}/notes")
def notes(shop: UUID, member: Annotated[Member, needs("shops.notes.view")]):
    return member.db.execute(
        "SELECT n.id, n.at, n.text, u.name AS by FROM shop_notes n JOIN panel_users u ON u.id = n.panel_user_id "
        "WHERE n.business_id = %s ORDER BY n.id DESC LIMIT 200", (shop,)).fetchall()


class NewNote(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


@router.post("/api/shops/{shop}/notes", status_code=204)
def add_note(shop: UUID, body: NewNote, member: Annotated[Member, needs("shops.notes.edit")]):
    find(member, shop)
    member.db.execute(
        "INSERT INTO shop_notes (business_id, panel_user_id, text) VALUES (%s, %s, %s)",
        (shop, member.user_id, body.text))
    member.log("Wrote a note about a shop", shop)


# ---- People ----


@router.get("/api/users")
def users(
    member: Annotated[Member, needs("users.list.view")], shop: UUID | None = None, search: str = "",
):
    """Up to 300. The search looks at names, usernames, shops and phone numbers."""
    member.looked("people in the shops", shop)
    return member.db.execute(
        "SELECT u.id, u.name, u.username, u.active, u.blocked_reason, u.removed_at, u.created_at, "
        "  r.name AS role, r.is_owner, CASE WHEN r.is_owner THEN NULL ELSE r.permissions END AS permissions, "
        "  b.id AS shop_id, b.name AS shop, b.code AS shop_code, "
        "  (SELECT max(at) FROM sign_ins i WHERE i.user_id = u.id AND i.ok) AS last_sign_in, "
        "  (SELECT count(*) FROM sessions x WHERE x.user_id = u.id AND x.expires_at > now()) AS devices "
        "FROM users u JOIN roles r ON r.id = u.role_id JOIN businesses b ON b.id = u.business_id "
        "JOIN subscriptions s ON s.business_id = b.id "
        "WHERE (%(shop)s::uuid IS NULL OR b.id = %(shop)s) AND (%(shop)s::uuid IS NOT NULL OR u.removed_at IS NULL) "
        "  AND (%(search)s = '' OR strpos(lower(concat_ws(' ', u.name, u.username, b.name, b.code, s.contact_phone, "
        "       s.contact_email)), lower(%(search)s)) > 0) "
        "ORDER BY u.removed_at IS NOT NULL, b.name, r.is_owner DESC, u.name LIMIT 300",
        {"shop": shop, "search": search.strip()},
    ).fetchall()


def find_user(member: Member, user: UUID) -> dict:
    row = member.db.execute(
        "SELECT u.id, u.name, u.business_id, u.blocked_reason, u.active, r.is_owner FROM users u "
        "JOIN roles r ON r.id = u.role_id WHERE u.id = %s AND u.removed_at IS NULL FOR UPDATE OF u", (user,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "No such person")
    return row


class NewPassword(BaseModel):
    password: Password | None = None  # Without one, the server makes one up.


@router.post("/api/users/{user}/password")
def set_user_password(
    user: UUID, body: NewPassword, member: Annotated[Member, needs("users.password.edit")],
):
    """The person has to choose their own at the next sign-in. The shop's history shows this."""
    person = find_user(member, user)
    # No letters that look alike, because these are read out on the phone.
    password = body.password or "-".join(
        "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(4)) for _ in range(3))
    member.db.execute(
        "UPDATE users SET password_hash = %s, new_password_due = true WHERE id = %s", (hash_password(password), user))
    member.db.execute("DELETE FROM sessions WHERE user_id = %s", (user,))
    turn_off(member.db, user)  # Their phone may be what is lost.
    member.log("Set a new password", person["business_id"], person=person["name"])
    return {"password": password}


@router.post("/api/users/{user}/block", status_code=204)
def block_user(user: UUID, body: Block, member: Annotated[Member, needs("users.block.edit")]):
    person = find_user(member, user)
    member.db.execute("UPDATE users SET blocked_reason = %s WHERE id = %s", (body.reason, user))
    member.db.execute("DELETE FROM sessions WHERE user_id = %s", (user,))
    member.log("Blocked a person", person["business_id"], person=person["name"], reason=body.reason)


@router.post("/api/users/{user}/unblock", status_code=204)
def unblock_user(user: UUID, member: Annotated[Member, needs("users.block.edit")]):
    person = find_user(member, user)
    member.db.execute("UPDATE users SET blocked_reason = NULL WHERE id = %s", (user,))
    member.log("Unblocked a person", person["business_id"], person=person["name"])


@router.post("/api/users/{user}/sign-out", status_code=204)
def sign_out_user(user: UUID, member: Annotated[Member, needs("users.block.edit")]):
    person = find_user(member, user)
    member.db.execute("DELETE FROM sessions WHERE user_id = %s", (user,))
    member.log("Signed a person out everywhere", person["business_id"], person=person["name"])


@router.delete("/api/users/{user}", status_code=204)
def remove_user(user: UUID, member: Annotated[Member, needs("users.remove.edit")]):
    person = find_user(member, user)
    if person["is_owner"] and not member.db.execute(
        "SELECT 1 FROM users u JOIN roles r ON r.id = u.role_id WHERE u.business_id = %s AND r.is_owner "
        "AND u.active AND u.id <> %s", (person["business_id"], user),
    ).fetchone():
        raise HTTPException(409, "This is the shop's only owner. Block them, or close the shop instead.")
    take_out(member.db, user)
    member.log("Removed a person", person["business_id"], person=person["name"])


# ---- Logs ----


@router.get("/api/sign-ins")
def sign_ins(
    member: Annotated[Member, needs("logs.signins.view")], shop: UUID | None = None, before_id: int | None = None,
    failed: bool = False,
):
    member.looked("sign-ins", shop)
    return member.db.execute(
        "SELECT i.id, i.at, i.ok, i.how, i.ip, i.device, u.name, b.name AS shop FROM sign_ins i "
        "JOIN users u ON u.id = i.user_id JOIN businesses b ON b.id = i.business_id "
        "WHERE (%(shop)s::uuid IS NULL OR i.business_id = %(shop)s) AND (%(before)s::bigint IS NULL OR i.id < %(before)s) "
        "  AND NOT (%(failed)s AND i.ok) ORDER BY i.id DESC LIMIT 200",
        {"shop": shop, "before": before_id, "failed": failed}).fetchall()


@router.get("/api/shops/{shop}/changes")
def changes(
    shop: UUID, member: Annotated[Member, needs("logs.changes.view")], before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
):
    member.looked("a shop's change history", shop)
    return member.db.execute(
        "SELECT c.id, c.at, coalesce(u.name, 'RetailersWish support') AS by, c.action, c.table_name, c.before, c.after "
        "FROM change_log c LEFT JOIN users u ON u.id = c.user_id "
        "WHERE c.business_id = %(shop)s AND (%(before)s::bigint IS NULL OR c.id < %(before)s) "
        "ORDER BY c.id DESC LIMIT %(limit)s", {"shop": shop, "before": before_id, "limit": limit}).fetchall()


@router.get("/api/log")
def team_log(
    member: Annotated[Member, needs("logs.team.view")], shop: UUID | None = None, before_id: int | None = None,
    kind: Literal["all", "changes"] = "all",
):
    return member.db.execute(
        "SELECT l.id, l.at, l.action, l.details, l.ip, u.name AS by, b.name AS shop FROM panel_log l "
        "JOIN panel_users u ON u.id = l.user_id LEFT JOIN businesses b ON b.id = l.shop "
        "WHERE (%(shop)s::uuid IS NULL OR l.shop = %(shop)s) AND (%(before)s::bigint IS NULL OR l.id < %(before)s) "
        "  AND (%(kind)s = 'all' OR l.action NOT IN ('Signed in', 'Signed out') AND NOT starts_with(l.action, 'Looked at')) ORDER BY l.id DESC LIMIT 200",
        {"shop": shop, "before": before_id, "kind": kind}).fetchall()
