"""What the Digital Personal Data Protection Act 2023 and its Rules of 2025 ask of a shop: a
notice, consent, and answers to people who ask about their data.

The shop decides about its customers' and staff's data (a "data fiduciary"). RetailersWish
handles it for the shop (a "data processor") and is itself responsible for the shop owners'
and users' own details. The notices are in frontend/src/notices.ts.
"""

from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg import Connection
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app import access
from app.core import IST, Caller, SignedIn, every_store, lock, needs, today, update
from app.db import transaction
from app.faults import visitor
from app.fields import Email, Name, Phone, ShopCode
from app.parties import find_party

router = APIRouter()

# The same dates stand in frontend/src/notices.ts. Change both when the wording changes in a
# way that matters. Owners are then asked to accept the terms again.
TERMS = "2026-12-25"
NOTICE = "2026-12-25"
ANSWER_DAYS = 90  # rule 14(3)
PER_SHOP, PER_PHONE = 30, 3  # requests from the page in an hour

SeeNotice = Annotated[Caller, needs("privacy.notice.view")]
EditNotice = Annotated[Caller, needs("privacy.notice.edit")]
SeeRequests = Annotated[Caller, needs("privacy.requests.view")]
EditRequests = Annotated[Caller, needs("privacy.requests.edit")]
SeeCustomers = Annotated[Caller, needs("customers.list.view")]
EditCustomers = Annotated[Caller, needs("customers.list.edit")]

Kind = Literal["see", "correct", "erase", "withdraw", "nominate", "complaint"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
RealPhone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9+ -]{10,20}$")]


# ---- Open to everyone ----


@router.get("/api/privacy")
def service_notice(request: Request):
    with transaction(request.app.state.pool) as db:
        row = db.execute(
            "SELECT seller_name AS name, seller_address AS address, "
            "  privacy_name, coalesce(nullif(privacy_phone, ''), support_phone) AS privacy_phone, "
            "  coalesce(nullif(privacy_email, ''), support_email) AS privacy_email FROM service_settings").fetchone()
    return {**row, "notice": NOTICE, "terms": TERMS}


def enter_shop(db: Connection, code: str) -> UUID:
    found = db.execute("SELECT find_privacy_shop(%s) AS id", (code.lower(),)).fetchone()["id"]
    if not found:
        raise HTTPException(404, "There is no such shop")
    db.execute("SELECT set_config('app.business_id', %s, true)", (str(found),))
    return found


NOTICE_OF = (
    "SELECT name, code, privacy_name, coalesce(nullif(privacy_phone, ''), phone) AS privacy_phone, privacy_email, "
    "  keep_bills, keep_rx, keep_customers, medical, point_spend > 0 AS points, online <> 'off' AS online "
    "FROM businesses"
)


@router.get("/api/privacy/{code}")
def shop_notice(code: ShopCode, request: Request):
    with transaction(request.app.state.pool) as db:
        enter_shop(db, code)
        shop = db.execute(NOTICE_OF).fetchone()
        service = db.execute("SELECT seller_name FROM service_settings").fetchone()["seller_name"]
    return {**shop, "processor": service, "notice": NOTICE}


class PersonRequest(BaseModel):
    id: UUID
    kind: Kind
    name: Name
    phone: RealPhone
    email: Email = ""
    text: Text = ""


def add_request(db: Connection, business: UUID, body: PersonRequest, user: UUID | None) -> dict:
    db.execute(
        "INSERT INTO privacy_requests (id, business_id, kind, name, phone, email, text, user_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
        (body.id, business, body.kind, body.name, body.phone, body.email, body.text, user))
    saved = db.execute("SELECT number, at FROM privacy_requests WHERE id = %s", (body.id,)).fetchone()
    if not saved:
        raise HTTPException(409, "Please try again")
    return {"number": saved["number"], "answer_by": saved["at"] + timedelta(days=ANSWER_DAYS)}


@router.post("/api/privacy/{code}/requests", status_code=201)
def send_request(code: ShopCode, body: PersonRequest, request: Request):
    """The shop checks who is asking before it answers, by calling the number it knows."""
    with transaction(request.app.state.pool) as db:
        business = enter_shop(db, code)
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{business}:privacy",))
        sent = db.execute(
            "SELECT count(*) AS shop, count(*) FILTER (WHERE phone_key(phone) = phone_key(%s)) AS phone "
            "FROM privacy_requests WHERE user_id IS NULL AND id <> %s AND at > now() - interval '1 hour'",
            (body.phone, body.id)).fetchone()
        if sent["shop"] >= PER_SHOP or sent["phone"] >= PER_PHONE:
            raise HTTPException(429, "Too many requests just now. Please call the shop.")
        return add_request(db, business, body, None)


# ---- The shop's notice and settings ----


def accepted(db: Connection) -> dict | None:
    return db.execute(
        "SELECT person, at FROM agreements WHERE version = %s ORDER BY at LIMIT 1", (TERMS,)).fetchone()


def agree(db: Connection, business: UUID, person: str, ip: str) -> None:
    db.execute("INSERT INTO agreements (business_id, person, version, ip) VALUES (%s, %s, %s, %s)",
               (business, person, TERMS, ip))


def to_do(caller: Caller) -> dict:
    """What the screens remind people of, whichever tab they are on."""
    return {
        "terms": caller.is_owner and not accepted(caller.db),
        "breaches": caller.db.execute(
            "SELECT count(*) AS n FROM breaches WHERE closed_at IS NULL").fetchone()["n"]
        if caller.can("privacy.breaches.view") else 0,
    }


REQUESTS = (
    "SELECT r.id, r.number, r.kind, r.name, r.phone, r.email, r.text, r.at, u.name AS by, "
    f"  r.at + interval '{ANSWER_DAYS} days' AS answer_by, "
    "  coalesce((SELECT CASE e.kind WHEN 'reopened' THEN 'open' ELSE e.kind END FROM privacy_request_events e "
    "    WHERE e.request_id = r.id AND e.kind <> 'note' ORDER BY e.seq DESC LIMIT 1), 'open') AS state "
    "FROM privacy_requests r LEFT JOIN users u ON u.id = r.user_id "
)


@router.get("/api/privacy-overview")
def overview(caller: SeeNotice):
    db = caller.db
    return {
        **db.execute(NOTICE_OF).fetchone(),
        "own": db.execute("SELECT privacy_name, privacy_phone, privacy_email FROM businesses").fetchone(),
        "accepted": accepted(db), "terms": TERMS, "notice": NOTICE,
        "open_requests": db.execute(
            f"SELECT count(*) AS n, min(answer_by) AS first FROM ({REQUESTS}) x WHERE state = 'open'").fetchone(),
        "open_breaches": db.execute(
            "SELECT count(*) AS n FROM breaches WHERE closed_at IS NULL").fetchone()["n"],
        "leaving": db.execute(
            "SELECT count(*) AS n FROM parties WHERE erase_on IS NOT NULL AND erased_at IS NULL").fetchone()["n"],
        "erased": db.execute("SELECT count(*) AS n FROM parties WHERE erased_at IS NOT NULL").fetchone()["n"],
    }


class NoticeEdit(BaseModel):
    privacy_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = None
    privacy_phone: Phone = None
    privacy_email: Email = None
    keep_bills: Annotated[int, Field(ge=8, le=20)] = None
    keep_rx: Annotated[int, Field(ge=3, le=20)] = None
    keep_customers: Annotated[int, Field(ge=1, le=20)] | None = None


@router.patch("/api/privacy-settings", status_code=204)
def edit_notice(body: NoticeEdit, caller: EditNotice):
    update(caller, "businesses", caller.business_id, body)


@router.post("/api/privacy-terms", status_code=204)
def accept_terms(caller: SignedIn, request: Request):
    if not caller.is_owner:
        raise HTTPException(403, "Only the owner can accept the terms for the shop")
    lock(caller, "terms")
    if not accepted(caller.db):
        name = caller.db.execute("SELECT name FROM users WHERE id = %s", (caller.user_id,)).fetchone()["name"]
        agree(caller.db, caller.business_id, name, visitor(request)[0])


@router.get("/api/access-log")
def access_log(caller: Annotated[Caller, needs("privacy.access.view")], before_id: int | None = None):
    return caller.db.execute(
        "SELECT a.id, a.at, a.what, a.ip, u.name AS by, coalesce(p.name, e.name, d.number, '') AS about "
        "FROM access_log a JOIN users u ON u.id = a.user_id LEFT JOIN parties p ON p.id = a.subject "
        "LEFT JOIN employees e ON e.id = a.subject LEFT JOIN documents d ON d.id = a.subject "
        "WHERE (%(before)s::bigint IS NULL OR a.id < %(before)s) ORDER BY a.id DESC LIMIT 200",
        {"before": before_id}).fetchall()


# ---- Requests ----


@router.get("/api/privacy-requests")
def requests(caller: SeeRequests, state: Literal["open", "all"] = "open"):
    return caller.db.execute(
        f"SELECT * FROM ({REQUESTS}) x WHERE %s = 'all' OR state = 'open' "
        "ORDER BY state = 'open' DESC, CASE WHEN state = 'open' THEN at END, at DESC LIMIT 500", (state,)).fetchall()


def find_request(caller: Caller, request_id: UUID) -> dict:
    row = caller.db.execute(f"SELECT * FROM ({REQUESTS}) x WHERE id = %s", (request_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return row


@router.get("/api/privacy-requests/{request_id}")
def one_request(request_id: UUID, caller: SeeRequests):
    return {**find_request(caller, request_id), "events": caller.db.execute(
        "SELECT e.seq, e.at, e.kind, e.text, u.name AS by FROM privacy_request_events e JOIN users u ON u.id = e.user_id "
        "WHERE e.request_id = %s ORDER BY e.seq", (request_id,)).fetchall()}


@router.post("/api/privacy-requests", status_code=201)
def write_down_request(body: PersonRequest, caller: EditRequests):
    """For someone who asked in the shop or on the phone."""
    return add_request(caller.db, caller.business_id, body, caller.user_id)


class Event(BaseModel):
    kind: Literal["note", "done", "refused", "reopened"]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


@router.post("/api/privacy-requests/{request_id}", status_code=204)
def add_event(request_id: UUID, body: Event, caller: EditRequests):
    lock(caller, request_id)
    now = find_request(caller, request_id)["state"]
    if body.kind != "note" and (now == "open") == (body.kind == "reopened"):
        raise HTTPException(409, "Someone else changed this request just now. Reload the page.")
    caller.db.execute(
        "INSERT INTO privacy_request_events (business_id, request_id, kind, text, user_id) VALUES (%s, %s, %s, %s, %s)",
        (caller.business_id, request_id, body.kind, body.text, caller.user_id))


# ---- Everything the shop holds about one person ----


class Who(BaseModel):
    phone: Phone = ""
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""

    @model_validator(mode="after")
    def enough(self):
        if not self.name and sum(c.isdigit() for c in self.phone) < 10:
            raise ValueError("enter the whole phone number, or a name")
        return self


# Title, the permission for data that not everyone may see, the query and why it is kept.
# "found" is every customer or supplier with this phone or name.
FOUND = (
    "SELECT id FROM parties WHERE erased_at IS NULL AND CASE WHEN %(phone)s <> '' "
    "THEN phone_key(phone) = phone_key(%(phone)s) ELSE lower(name) = lower(%(name)s) END"
)


def same(phone: str, name: str) -> str:
    return (f"CASE WHEN %(phone)s <> '' THEN phone_key({phone}) = phone_key(%(phone)s) "
            f"ELSE lower({name}) = lower(%(name)s) END")


SECTIONS = [
    ("Customer and supplier record", None,
     ("SELECT p.name AS \"Name\", p.phone AS \"Phone\", p.gstin AS \"GSTIN\", concat_ws(', ', nullif(p.address, ''), "
     "  nullif(p.city, ''), nullif(p.pincode, '')) AS \"Address\", p.created_at::date AS \"Since\", p.birthday AS \"Birthday (month-day)\", "
     "  (SELECT CASE WHEN c.given THEN 'Yes' ELSE 'No' END FROM consents c WHERE c.party_id = p.id "
     "    ORDER BY c.seq DESC LIMIT 1) AS \"Agreed to offers\" "
     f"FROM parties p WHERE p.id IN ({FOUND}) ORDER BY p.name"),
     "To keep the account, dues and points"),
    ("Bills, returns and purchases", None,
     ("SELECT d.number AS \"Number\", (d.at AT TIME ZONE 'Asia/Kolkata')::date AS \"Date\", d.party_name AS \"Name on it\", "
     "  round(d.total / 100.0, 2)::text AS \"Total (₹)\" FROM documents d WHERE d.party_id IN "
     f"({FOUND}) ORDER BY d.at DESC LIMIT 2000"),
     "GST law asks for bills to be kept"),
    ("Payments and dues", None,
     ("SELECT (e.at AT TIME ZONE 'Asia/Kolkata')::date AS \"Date\", e.kind AS \"Entry\", "
     f"  round(e.amount / 100.0, 2)::text AS \"Amount (₹)\", e.note AS \"Note\" FROM party_entries e WHERE e.party_id IN ({FOUND}) "
     "ORDER BY e.at DESC LIMIT 2000"), "Part of the shop's accounts"),
    ("Requests for an approval", "approvals.requests.view",
     ("SELECT (a.at AT TIME ZONE 'Asia/Kolkata')::date AS \"Date\", a.text AS \"What\", a.note AS \"Note\" FROM approvals a "
     f"WHERE a.party_id IN ({FOUND}) ORDER BY a.at DESC LIMIT 1000"), "To let a second person decide about credit and refunds"),
    ("Instalments", "customers.instalments.view",
     ("SELECT i.number AS \"Number\", s.due AS \"Due\", round(s.amount / 100.0, 2)::text AS \"Amount (₹)\" "
     "FROM instalment_plans i JOIN instalments s ON s.plan_id = i.id "
     f"WHERE i.party_id IN ({FOUND}) ORDER BY i.at DESC, s.due"), "To know when dues have to be paid"),
    ("Crates and deposits", "field.crates.view",
     ("SELECT (m.at AT TIME ZONE 'Asia/Kolkata')::date AS \"Date\", k.name AS \"Kind\", m.count AS \"Given (less than 0: brought back)\", "
     "  round(m.deposit / 100.0, 2)::text AS \"Deposit (₹)\", m.note AS \"Note\" FROM crate_moves m "
     f"JOIN crate_kinds k ON k.id = m.kind_id WHERE m.party_id IN ({FOUND}) ORDER BY m.at DESC LIMIT 1000"),
     "To get the crates back and to give back the deposit"),
    ("Repairs and alterations", "services.workshop.view",
     ("SELECT w.number AS \"Number\", (w.at AT TIME ZONE 'Asia/Kolkata')::date AS \"Date\", w.party_name AS \"Name\", "
     "  w.phone AS \"Phone\", w.thing AS \"What\", w.wanted AS \"Work\", w.measures::text AS \"Measurements\" FROM work_orders w "
     f"WHERE w.party_id IN ({FOUND}) OR {same('w.phone', 'w.party_name')} ORDER BY w.at DESC LIMIT 1000"), "To do the work and give it back"),
    ("Daily deliveries", "services.rounds.view",
     ("SELECT i.name AS \"Item\", (o.qty / 1000.0)::text AS \"Quantity\", o.starts AS \"From\", o.ends AS \"Until\" "
     f"FROM standing_orders o JOIN items i ON i.id = o.item_id WHERE o.party_id IN ({FOUND}) ORDER BY o.starts DESC"),
     "To deliver every day"),
    ("Home deliveries", None,
     ("SELECT d.number AS \"Bill\", y.address AS \"Address\", y.phone AS \"Phone\" FROM deliveries y "
     f"JOIN documents d ON d.id = y.document_id WHERE d.party_id IN ({FOUND}) OR {same('y.phone', 'd.party_name')} "
     "ORDER BY d.at DESC LIMIT 1000"), "Part of the bill"),
    ("Quotations and orders", None,
     ("SELECT o.number AS \"Number\", (o.at AT TIME ZONE 'Asia/Kolkata')::date AS \"Date\", o.party_name AS \"Name\", "
     f"  o.phone AS \"Phone\", o.address AS \"Address\" FROM sale_orders o WHERE o.party_id IN ({FOUND}) "
     f"OR {same('o.phone', 'o.party_name')} ORDER BY o.at DESC LIMIT 1000"), "To deliver what was ordered"),
    ("Cheques", "customers.list.view",
     ("SELECT c.day AS \"Date\", c.number AS \"Number\", c.bank AS \"Bank\", round(c.amount / 100.0, 2)::text AS \"Amount (₹)\", c.state AS \"State\" "
     f"FROM cheques c JOIN parties p ON p.id = c.party_id WHERE {same('p.phone', 'p.name')} ORDER BY c.day DESC LIMIT 1000"), "Payments"),
    ("Charges that come back", "services.rounds.view",
     ("SELECT i.name AS \"For\", round(c.price / 100.0, 2)::text AS \"Price (₹)\", c.next_on AS \"Next bill\", c.ends AS \"Until\", c.note AS \"Note\" "
     f"FROM contracts c JOIN parties p ON p.id = c.party_id JOIN items i ON i.id = c.item_id WHERE {same('p.phone', 'p.name')} ORDER BY c.next_on"),
     "Agreed with the customer"),
    ("Orders from the online page", None,
     ("SELECT (o.at AT TIME ZONE 'Asia/Kolkata')::date AS \"Date\", o.name AS \"Name\", o.phone AS \"Phone\", "
     f"  o.address AS \"Address\", o.note AS \"Note\" FROM online_orders o WHERE {same('o.phone', 'o.name')} "
     "ORDER BY o.at DESC LIMIT 1000"), "To deliver what was ordered"),
    ("Prescriptions", "medical.register.view",
     ("SELECT d.number AS \"Bill\", (d.at AT TIME ZONE 'Asia/Kolkata')::date AS \"Date\", r.patient AS \"Patient\", "
     "  r.patient_address AS \"Address\", r.phone AS \"Phone\", r.doctor AS \"Doctor\", "
     "  (SELECT string_agg(l.name, ', ' ORDER BY l.line) FROM document_lines l WHERE l.document_id = d.id) AS \"Medicines\", "
     "  r.guardian AS \"Parent or guardian\" FROM prescriptions r JOIN documents d ON d.id = r.document_id "
     f"WHERE {same('r.phone', 'r.patient')} ORDER BY d.at DESC LIMIT 1000"),
     "The Drugs Rules ask for a record of prescription medicines"),
    ("Employee record", "staff.employees.view",
     ("SELECT e.name AS \"Name\", e.phone AS \"Phone\", e.title AS \"Work\", e.joined AS \"Joined\", e.left_on AS \"Left\", e.device_number AS \"Number on the fingerprint device\" "
     f"FROM employees e WHERE e.erased_at IS NULL AND {same('e.phone', 'e.name')} ORDER BY e.name"),
     "For attendance, wages, PF and ESI"),
    ("Salaries", "staff.salaries.view",
     ("SELECT p.number AS \"Payslip\", to_char(p.month, 'Mon YYYY') AS \"Month\", round(p.gross / 100.0, 2)::text AS \"Gross (₹)\", "
     "  round(p.net / 100.0, 2)::text AS \"Paid out (₹)\" FROM payslips p JOIN employees e ON e.id = p.employee_id "
     f"WHERE {same('e.phone', 'e.name')} ORDER BY p.month DESC"), "Labour and tax law ask for wage records"),
    ("Extras and deductions", "staff.salaries.view",
     ("SELECT x.day AS \"Date\", round(x.amount / 100.0, 2)::text AS \"Amount (₹)\", x.note AS \"For\" FROM staff_extras x "
     f"JOIN employees e ON e.id = x.employee_id WHERE {same('e.phone', 'e.name')} ORDER BY x.day DESC"), "Part of the salary"),
    ("Requests for leave", "staff.attendance.view",
     ("SELECT x.first AS \"From\", x.last AS \"To\", x.reason AS \"Reason\" FROM leave_requests x "
     f"JOIN employees e ON e.id = x.employee_id WHERE {same('e.phone', 'e.name')} ORDER BY x.first DESC"), "For attendance"),
    ("Papers and things of the shop", "staff.employees.view",
     ("SELECT x.name AS \"Name\", x.number AS \"Number\", x.until AS \"Until\" FROM staff_things x "
     f"JOIN employees e ON e.id = x.employee_id WHERE {same('e.phone', 'e.name')} ORDER BY x.name"), "For the work"),
    ("Times of coming and going", "staff.attendance.view",
     ("SELECT x.at AT TIME ZONE 'Asia/Kolkata' AS \"Time\", CASE WHEN x.going THEN 'Went' ELSE 'Came' END AS \"What\" FROM clockings x "
     f"JOIN employees e ON e.id = x.employee_id WHERE {same('e.phone', 'e.name')} ORDER BY x.at DESC LIMIT 1000"), "For attendance"),
    ("Salespeople", "staff.salespeople.view",
     f"SELECT s.name AS \"Name\", s.phone AS \"Phone\" FROM salespeople s WHERE {same('s.phone', 's.name')} ORDER BY s.name",
     "For commission"),
    ("Requests about personal data", None,
     ("SELECT r.number AS \"Number\", (r.at AT TIME ZONE 'Asia/Kolkata')::date AS \"Date\", r.kind AS \"Kind\", r.text AS \"Text\" "
     f"FROM privacy_requests r WHERE {same('r.phone', 'r.name')} ORDER BY r.at DESC"), "Proof that it was answered"),
]


@router.post("/api/privacy-person")
def person(body: Who, caller: EditRequests, request: Request):
    """Sent as a POST so that no phone number ends up in an address or a server's log."""
    values = {"phone": body.phone, "name": body.name}
    sections, hidden = [], []
    with every_store(caller):
        for title, permission, query, why in SECTIONS:
            if permission and not caller.can(permission):
                hidden.append(title)
                continue
            rows = caller.db.execute(query, values).fetchall()
            if rows:
                sections.append({"title": title, "why": why, "columns": list(rows[0]),
                                 "rows": [[row[key] for key in row] for row in rows]})
        records = caller.db.execute(
            "SELECT p.id, p.name, p.phone, p.kind, p.erase_on, "
            "  coalesce((SELECT sum(amount) FROM party_entries e WHERE e.party_id = p.id), 0)::bigint AS balance "
            f"FROM parties p WHERE p.id IN ({FOUND}) ORDER BY p.name", values).fetchall()
    access.note(caller.db, caller.business_id, caller.user_id, "Everything about one person",
                records[0]["id"] if records else None, visitor(request)[0])
    return {"sections": sections, "hidden": hidden, "records": records}


# ---- Erasing ----


@router.post("/api/privacy-erase/{party_id}")
def erase(party_id: UUID, caller: EditRequests):
    """The record is out of use at once. It is wiped a year after the last bill or payment,
    because rule 8(3) asks everyone to keep personal data for a year."""
    lock(caller, party_id)
    with every_store(caller):
        party = caller.db.execute(
            "SELECT p.kind, p.phone, p.erased_at, "
            "  coalesce((SELECT sum(amount) FROM party_entries e WHERE e.party_id = p.id), 0)::bigint AS balance, "
            "  coalesce((SELECT sum(deposit) FROM crate_moves m WHERE m.party_id = p.id), 0)::bigint AS deposit, "
            "  greatest(p.created_at, (SELECT max(at) FROM party_entries e WHERE e.party_id = p.id), "
            "    (SELECT max(at) FROM documents d WHERE d.party_id = p.id), "
            "    (SELECT max(at) FROM sale_orders o WHERE o.party_id = p.id)) AS last "
            "FROM parties p WHERE p.id = %s", (party_id,)).fetchone()
        if not party or party["erased_at"]:
            raise HTTPException(404, "Not found")
        if party["balance"] or party["deposit"]:
            raise HTTPException(409, "There is still money to settle with this person. Settle it first.")
        day = max(today(), party["last"].astimezone(IST).date() + timedelta(days=366))
        caller.db.execute("UPDATE parties SET active = false, erase_on = %s WHERE id = %s", (day, party_id))
        if party["kind"] == "customer":
            set_consent(caller, party_id, False, "erased")
        stop_refills(caller, party["phone"])
    return {"erase_on": day}


@router.delete("/api/privacy-erase/{party_id}", status_code=204)
def keep(party_id: UUID, caller: EditRequests):
    done = caller.db.execute(
        "UPDATE parties SET active = true, erase_on = NULL WHERE id = %s AND erase_on IS NOT NULL AND erased_at IS NULL",
        (party_id,))
    if not done.rowcount:
        raise HTTPException(404, "Not found")


# ---- Consent ----


def set_consent(caller: Caller, party_id: UUID, given: bool, how: str) -> None:
    caller.db.execute(
        "INSERT INTO consents (business_id, party_id, given, how, notice, user_id) VALUES (%s, %s, %s, %s, %s, %s)",
        (caller.business_id, party_id, given, how, NOTICE, caller.user_id))


class Consent(BaseModel):
    given: bool
    how: Literal["in_person", "phone", "message", "written"]
    adult: bool = False


@router.get("/api/customers/{party_id}/consent")
def consent(party_id: UUID, caller: SeeCustomers):
    find_party(caller, party_id, "customer")
    return caller.db.execute(
        "SELECT c.seq, c.given, c.how, c.notice, c.at, u.name AS by FROM consents c JOIN users u ON u.id = c.user_id "
        "WHERE c.party_id = %s ORDER BY c.seq DESC", (party_id,)).fetchall()


@router.post("/api/customers/{party_id}/consent", status_code=204)
def change_consent(party_id: UUID, body: Consent, caller: EditCustomers):
    find_party(caller, party_id, "customer")
    if body.given and not body.adult:
        # Section 9(3) forbids advertising that is directed at children.
        raise HTTPException(422, "Offers can only be sent to people who are 18 or older")
    set_consent(caller, party_id, body.given, body.how)


def stop_refills(caller: Caller, phone: str) -> None:
    digits = "".join(filter(str.isdigit, phone))[-10:]
    if len(digits) == 10:
        caller.db.execute("INSERT INTO refill_stops (business_id, phone, user_id) VALUES (%s, %s, %s)",
                          (caller.business_id, digits, caller.user_id))


class Stop(BaseModel):
    phone: RealPhone


@router.post("/api/medical/refill-stops", status_code=204)
def no_more_refills(body: Stop, caller: Annotated[Caller, needs("medical.refills.edit", "privacy.requests.edit")]):
    stop_refills(caller, body.phone)


# ---- The signed-in person's own data ----


@router.get("/api/me/data")
def my_data(caller: SignedIn):
    """What is held about the person who is signed in. Their pay is on "My pay"."""
    db, me = caller.db, (caller.user_id,)
    with every_store(caller):
        return {
            "login": db.execute(
                "SELECT u.name, u.username, u.email, u.phone, u.google_email, r.name AS role, s.name AS store, u.created_at FROM users u "
                "JOIN roles r ON r.id = u.role_id LEFT JOIN stores s ON s.id = u.store_id WHERE u.id = %s", me).fetchone(),
            "employee": db.execute(
                "SELECT name, phone, title, joined FROM employees WHERE user_id = %s", me).fetchone(),
            "sign_ins": db.execute(
                "SELECT id, at, ok, ip, device FROM sign_ins WHERE user_id = %s ORDER BY id DESC LIMIT 100", me).fetchall(),
            "opened_by": db.execute(
                "SELECT count(*) AS n FROM access_log a JOIN employees e ON e.id = a.subject WHERE e.user_id = %s", me
            ).fetchone()["n"],
        }
