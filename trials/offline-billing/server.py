"""Offline billing trial. Throwaway code: no logins, one shop, run it locally only."""

import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import psycopg
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

HERE = Path(__file__).parent
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql:///offline_trial")
IST = timezone(timedelta(hours=5, minutes=30))

SAMPLE_ITEMS = [
    (1, "8900000000011", "Basmati rice 1 kg", 14500, 20),
    (2, "8900000000028", "Toor dal 1 kg", 16800, 20),
    (3, "8900000000035", "Bath soap", 4200, 50),
    (4, "8900000000042", "Steel bottle (last piece)", 39900, 1),
]


def connect():
    return psycopg.connect(DATABASE_URL)


@asynccontextmanager
async def lifespan(_app):
    with connect() as db:
        db.execute((HERE / "schema.sql").read_text())
        for item_id, barcode, name, price, opening in SAMPLE_ITEMS:
            added = db.execute(
                "INSERT INTO items VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id",
                (item_id, barcode, name, price),
            ).fetchone()
            if added:
                db.execute(
                    "INSERT INTO stock_moves (item_id, quantity) VALUES (%s, %s)",
                    (item_id, opening),
                )
    yield


app = FastAPI(lifespan=lifespan)


class Claim(BaseModel):
    counter: str = Field(min_length=1, max_length=40)
    device_id: UUID


class Line(BaseModel):
    item_id: int
    quantity: int = Field(gt=0, le=10_000)
    price_paise: int = Field(ge=0, le=100_000_000)


class Bill(BaseModel):
    id: UUID
    series: str
    seq: int = Field(gt=0, le=999_999)
    number: str
    billed_at: AwareDatetime
    total_paise: int
    lines: list[Line] = Field(min_length=1)


def financial_year(moment: datetime) -> str:
    """Indian financial year, April to March: 24 Dec 2026 gives '2627'."""
    local = moment.astimezone(IST)
    start = local.year if local.month >= 4 else local.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


@app.post("/api/claim")
def claim(body: Claim):
    with connect() as db:
        db.execute("LOCK TABLE series IN SHARE ROW EXCLUSIVE MODE")
        row = db.execute(
            "SELECT code FROM series WHERE counter = %s AND device_id = %s",
            (body.counter, body.device_id),
        ).fetchone()
        if not row:
            row = db.execute(
                "INSERT INTO series (code, counter, device_id) "
                "SELECT 'S' || (count(*) + 1), %s, %s FROM series RETURNING code",
                (body.counter, body.device_id),
            ).fetchone()
    return {"series": row[0]}


@app.get("/api/items")
def items():
    with connect() as db:
        rows = db.execute(
            "SELECT i.id, i.barcode, i.name, i.price_paise, "
            "       (SELECT coalesce(sum(quantity), 0) FROM stock_moves WHERE item_id = i.id) "
            "FROM items i ORDER BY i.id"
        ).fetchall()
    return [
        dict(zip(("id", "barcode", "name", "price_paise", "stock"), row)) for row in rows
    ]


def problem_with(bill: Bill) -> str | None:
    year = financial_year(bill.billed_at)
    if bill.number != f"{bill.series}/{year}/{bill.seq:06d}":
        return "number does not match its series, year and sequence"
    if bill.total_paise != sum(line.quantity * line.price_paise for line in bill.lines):
        return "total does not match the lines"
    return None


def save(db, bill: Bill) -> dict:
    """Save one bill once. Sending the same bill again is safe and changes nothing."""
    problem = problem_with(bill)
    if problem:
        return {"status": "rejected", "reason": problem}
    lines = [line.model_dump() for line in bill.lines]
    try:
        with db.transaction():
            added = db.execute(
                "INSERT INTO bills (id, number, series, financial_year, seq, billed_at, total_paise, lines) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING RETURNING id",
                (bill.id, bill.number, bill.series, financial_year(bill.billed_at),
                 bill.seq, bill.billed_at, bill.total_paise, Jsonb(lines)),
            ).fetchone()
            if added:
                for line in bill.lines:
                    db.execute(
                        "INSERT INTO stock_moves (item_id, quantity, bill_id) VALUES (%s, %s, %s)",
                        (line.item_id, -line.quantity, bill.id),
                    )
                return {"status": "saved"}
    except psycopg.errors.UniqueViolation:
        pass  # Looked up below: the same bill arriving twice at once, or a number clash.
    except psycopg.errors.ForeignKeyViolation:
        return {"status": "rejected", "reason": "unknown item or series"}
    stored = db.execute(
        "SELECT number, total_paise, lines FROM bills WHERE id = %s", (bill.id,)
    ).fetchone()
    if not stored:
        return {"status": "rejected", "reason": "number already used by another bill"}
    if stored == (bill.number, bill.total_paise, lines):
        return {"status": "already_saved"}
    return {"status": "rejected", "reason": "a different bill was saved with this ID"}


@app.post("/api/bills")
def receive(bills: list[dict]):
    # Each bill is checked on its own, so one bad bill cannot hold up the rest.
    results = []
    with connect() as db:
        for raw in bills:
            try:
                result = save(db, Bill.model_validate(raw))
            except ValidationError as error:
                result = {"status": "rejected", "reason": f"invalid bill: {error.errors()[0]['msg']}"}
            results.append({"id": raw.get("id"), **result})
    return results


app.mount("/", StaticFiles(directory=HERE / "static", html=True))
