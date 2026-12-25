"""Messages that go out by themselves: bills, overdue dues and refills on WhatsApp, and the
day's figures by email. app/jobs.py runs these every ten minutes."""

import os
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta

from app import messages, orders, payroll, sale_orders, statements, whatsapp
from app.bill_links import token_for
from app.core import IST, Caller, day_start, held_by, today
from app.dues import OVERDUE
from app.licences import licences
from app.money import NOT_CANCELLED, NOT_COSTS
from app.reports import today_summary

AT_ONCE = 40  # messages in one go, for each kind
DAY = range(9, 20)  # hours in which people may get a message
EVENING = 21


def rupees(paise: int) -> str:
    """₹1,23,456.50, with commas as India writes them."""
    whole, part = divmod(abs(paise), 100)
    text = str(whole)
    head, tail = text[:-3], text[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"{'-' if paise < 0 else ''}₹{tail}" + (f".{part:02d}" if part else "")


def note(caller: Caller, kind: str, subject, problem: str = "") -> None:
    caller.db.execute(
        "INSERT INTO sent_messages (business_id, kind, subject, problem) VALUES (%s, %s, %s, %s)",
        (caller.business_id, kind, subject, problem[:300]))


def by_whatsapp(caller: Caller, kind: str, rows: Callable[[dict], Iterable[tuple]], hours: bool = True) -> int:
    """rows gives (subject, phone, values). A message that fails is noted and not tried again
    for a while. When three fail in a row the keys or the template are probably wrong."""
    shop = caller.db.execute("SELECT * FROM businesses").fetchone()
    held = shop[f"wa_{kind}"] and whatsapp.keys(caller)
    if not held or hours and datetime.now(IST).hour not in DAY:
        return 0
    sent = failed = 0
    for subject, phone, values in rows(shop):
        try:
            whatsapp.send(held, phone, shop[f"wa_{kind}"], shop["wa_language"], *values)
        except whatsapp.NotSent as problem:
            note(caller, kind, subject, str(problem))
            failed += 1
            if failed == 3 and not sent:
                break
        else:
            note(caller, kind, subject)
            sent += 1
    return sent


NOT_YET = "NOT EXISTS (SELECT FROM sent_messages m WHERE m.kind = '{kind}' AND m.subject = {of} AND m.at > now() - {since})"


def send_bills(caller: Caller) -> int:
    """New bills of customers with a phone. Not older ones, such as from before this was turned on."""
    home = os.environ.get("PUBLIC_URL", "").rstrip("/")
    if not home:
        return 0

    def rows(shop: dict):
        for one in caller.db.execute(
            "SELECT d.id, d.total, p.name, p.phone FROM documents d JOIN parties p ON p.id = d.party_id "
            "WHERE d.kind = 'sale' AND d.received_at > now() - interval '2 hours' AND p.phone <> '' AND p.active AND "
            + NOT_YET.format(kind="bill", of="d.id", since="interval '1 day'") + " ORDER BY d.received_at LIMIT %s", (AT_ONCE,),
        ).fetchall():
            link = f"{home}/#/bill/{token_for(caller.db, caller.business_id, one['id'])}"
            yield one["id"], one["phone"], (one["name"], shop["name"], rupees(one["total"]), link)
    return by_whatsapp(caller, "bill", rows, hours=False)


def remind_dues(caller: Caller) -> int:
    def rows(shop: dict):
        for one in caller.db.execute(
            f"SELECT * FROM (SELECT p.id, p.name, p.phone, {OVERDUE} AS overdue FROM parties p "
            "  WHERE p.kind = 'customer' AND p.active AND p.phone <> '' AND "
            + NOT_YET.format(kind="due", of="p.id", since="make_interval(days => %s)") + ") x "
            "WHERE overdue > 0 ORDER BY overdue DESC LIMIT %s", (shop["wa_due_days"], AT_ONCE),
        ).fetchall():
            yield one["id"], one["phone"], (one["name"], rupees(one["overdue"]), shop["name"])
    return by_whatsapp(caller, "due", rows)


def send_statements(caller: Caller) -> int:
    """In the first days of a month, to customers who owe something or paid last month."""
    home = os.environ.get("PUBLIC_URL", "").rstrip("/")
    if not home or today().day > 7:
        return 0

    def rows(shop: dict):
        first = today().replace(day=1)
        for one in caller.db.execute(
            "SELECT * FROM (SELECT p.id, p.name, p.phone, coalesce(sum(e.amount), 0)::bigint AS balance, "
            "    bool_or(e.at >= %(last)s) AS lately FROM parties p JOIN party_entries e ON e.party_id = p.id "
            "  WHERE p.kind = 'customer' AND p.active AND p.phone <> '' AND "
            + NOT_YET.format(kind="statement", of="p.id", since="interval '20 days'") + " GROUP BY p.id) x "
            "WHERE balance > 0 OR (lately AND balance <> 0) ORDER BY balance DESC LIMIT %(most)s",
            {"last": day_start((first - timedelta(days=1)).replace(day=1)), "most": AT_ONCE},
        ).fetchall():
            link = f"{home}/#/statement/{statements.token_for(caller.db, caller.business_id, one['id'])}"
            yield one["id"], one["phone"], (one["name"], shop["name"], rupees(one["balance"]), link)
    return by_whatsapp(caller, "statement", rows)


def remind_refills(caller: Caller) -> int:
    """Only patients who said yes, and whom nobody called yet."""
    def rows(shop: dict):
        for one in caller.db.execute(
            "SELECT r.document_id AS id, r.patient, r.refill_on, coalesce(nullif(r.phone, ''), p.phone, '') AS phone "
            "FROM prescriptions r JOIN documents d ON d.id = r.document_id LEFT JOIN parties p ON p.id = d.party_id "
            "WHERE r.refill_ok AND r.refill_on BETWEEN %(day)s AND %(day)s + 3 "
            "  AND coalesce(nullif(r.phone, ''), p.phone, '') <> '' "
            "  AND NOT EXISTS (SELECT FROM refill_calls c WHERE c.document_id = r.document_id) "
            "  AND NOT EXISTS (SELECT FROM refill_stops t WHERE t.at > d.at AND t.phone IN "
            "    (phone_key(r.phone), phone_key(coalesce(p.phone, '')))) AND "
            + NOT_YET.format(kind="refill", of="r.document_id", since="interval '30 days'")
            + " ORDER BY r.refill_on LIMIT %(most)s", {"day": today(), "most": AT_ONCE},
        ).fetchall():
            yield one["id"], one["phone"], (one["patient"], f"{one['refill_on']:%d-%m-%Y}", shop["name"])
    return by_whatsapp(caller, "refill", rows)


# ---- The day's figures by email ----


def summary_text(caller: Caller) -> str:
    day = today_summary(caller)
    lines = [
        f"Sales: {rupees(day['sales'])} in {day['bills']} bills", f"Returned: {rupees(day['returns'])}", "",
        "Money received:", *(f"  {one['method'].upper() if one['method'] == 'upi' else one['method'].title()}: "
                             f"{rupees(one['amount'])}" for one in day["received"]), "",
    ]
    if "customer_dues" in day:
        lines.append(f"Customers owe: {rupees(day['customer_dues'])}")
    if "supplier_dues" in day:
        lines.append(f"The shop owes suppliers: {rupees(day['supplier_dues'])}")
    if "low_stock" in day:
        lines.append(f"Items running low: {day['low_stock']}")
    day_now = today()
    if caller.can("money.expenses.view"):
        spent = caller.db.execute(
            "SELECT -coalesce(sum(amount), 0)::bigint AS n FROM money_entries m WHERE at >= %s AND kind = 'expense' "
            f"AND category <> ALL(%s) AND {NOT_CANCELLED}", (day_start(day_now), list(NOT_COSTS))).fetchone()["n"]
        lines.append(f"Expenses: {rupees(spent)}")
    if caller.can("purchases.orders.view"):
        late = caller.db.execute(
            f"SELECT count(*) AS n FROM ({orders.LISTING}) o WHERE state IN ('open', 'partly') AND expected < %s", (day_now,)).fetchone()["n"]
        if late:
            lines.append(f"Orders that suppliers have not delivered in time: {late}")
    if caller.can("billing.orders.view"):
        due = caller.db.execute(
            f"SELECT count(*) AS n FROM ({sale_orders.LISTING}) o WHERE kind = 'order' AND state IN ('open', 'partly') AND due <= %s",
            (day_now + timedelta(days=1),)).fetchone()["n"]
        if due:
            lines.append(f"Customer orders due by tomorrow: {due}")
    if caller.can("staff.salaries.view"):
        owed = sum(max(one, 0) for one in payroll.staff_balances(caller, "salary").values())
        if owed:
            lines.append(f"Salaries still to pay: {rupees(owed)}")
    if day["to_check"]:
        lines.append(f"Bills to look at: {day['to_check']}")
    for one in licences(caller) if caller.can("stores.list.view") else []:
        lines.append(f"{one['what']} of {one['name']}: until {one['until']:%d-%m-%Y}")
    return "\n".join(lines)


def send_summaries(caller: Caller) -> int:
    """Once, in the evening, to people who asked for it and whose address is proven. Each
    sees only what their role allows."""
    now = datetime.now(IST)
    keys = now.hour >= EVENING and messages.keys_for(caller.db, "email")
    if not keys:
        return 0
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    shop = caller.db.execute("SELECT name FROM businesses").fetchone()["name"]
    people = caller.db.execute(
        "SELECT u.id, u.email, u.store_id, r.is_owner, r.permissions FROM users u JOIN roles r ON r.id = u.role_id "
        "WHERE u.active AND u.daily_summary AND u.email_verified_at IS NOT NULL AND NOT EXISTS (SELECT FROM sent_messages m "
        "  WHERE m.kind = 'summary' AND m.subject = u.id AND m.at >= %s)", (midnight,),
    ).fetchall()
    sent = 0
    before = caller.permissions
    for one in people:
        caller.permissions = held_by(one)
        if not caller.can("reports.sales.view") or one["store_id"]:
            continue
        try:
            messages.send_email(
                keys, one["email"], f"{shop}: {now:%d-%m-%Y}",
                f"{shop}, {now:%d-%m-%Y}\n\n{summary_text(caller)}\n\n"
                "You get this because you turned it on under My account. Turn it off there.\n")
        except messages.NotSent as problem:
            note(caller, "summary", one["id"], str(problem))
        else:
            note(caller, "summary", one["id"])
            sent += 1
    caller.permissions = before
    return sent
