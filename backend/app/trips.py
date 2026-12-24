"""Loading sheets: bills that go out in one vehicle, what to load, and what came of each."""

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from app.core import Caller, between, every_store, lock, needs, one_store
from app.deliveries import LISTING, Delivery, Step, add_delivery, take_step
from app.documents import next_number
from app.fields import Name, Note

router = APIRouter()

See = Annotated[Caller, needs("field.trips.view")]
Edit = Annotated[Caller, needs("field.trips.edit")]


class NewTrip(BaseModel):
    id: UUID
    driver: Name
    vehicle: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, max_length=20)] = ""
    note: Note = ""
    bills: Annotated[list[UUID], Field(min_length=1, max_length=300)]


@router.get("/api/trips")
def trips(start: date, end: date, caller: See):
    """Trips that still have a bill on the way, and those of this period."""
    return caller.db.execute(
        "SELECT * FROM (SELECT t.id, t.number, t.at, t.vehicle, t.driver, t.note, s.name AS store, "
        "  count(*) AS bills, count(*) FILTER (WHERE e.kind = 'sent') AS on_the_way, "
        "  sum(d.total)::bigint AS total "
        "FROM trips t JOIN stores s ON s.id = t.store_id JOIN trip_bills b ON b.trip_id = t.id "
        "JOIN documents d ON d.id = b.document_id LEFT JOIN LATERAL (SELECT kind FROM delivery_events v "
        "  WHERE v.document_id = d.id ORDER BY v.seq DESC LIMIT 1) e ON true "
        "GROUP BY t.id, s.name) t WHERE on_the_way > 0 OR (at >= %s AND at < %s) ORDER BY at DESC",
        between(start, end),
    ).fetchall()


@router.get("/api/trips/ready")
def ready(caller: Edit):
    """Bills of the last days for customers on a beat, or marked for delivery, that have
    not left yet."""
    return caller.db.execute(
        "SELECT d.id, d.number, d.at, d.party_name, d.total, coalesce(b.name, '') AS beat, "
        "  coalesce(y.address, nullif(concat_ws(', ', nullif(p.address, ''), nullif(p.city, '')), ''), '') AS address "
        "FROM documents d LEFT JOIN parties p ON p.id = d.party_id LEFT JOIN beats b ON b.id = p.beat_id "
        "LEFT JOIN deliveries y ON y.document_id = d.id LEFT JOIN LATERAL (SELECT kind FROM delivery_events v "
        "  WHERE v.document_id = d.id ORDER BY v.seq DESC LIMIT 1) e ON true "
        "WHERE d.kind = 'sale' AND d.at > now() - interval '30 days' "
        "  AND (p.beat_id IS NOT NULL OR y.document_id IS NOT NULL) "
        "  AND coalesce(e.kind, 'came_back') = 'came_back' "
        "  AND d.total > coalesce((SELECT sum(r.total) FROM documents r WHERE r.original_id = d.id "
        "    AND r.kind = 'sale_return'), 0) "
        "ORDER BY b.name NULLS LAST, d.at"
    ).fetchall()


@router.post("/api/trips", status_code=201)
def add_trip(body: NewTrip, caller: Edit):
    lock(caller, body.id)
    with every_store(caller):
        done = caller.db.execute("SELECT id, number FROM trips WHERE id = %s", (body.id,)).fetchone()
    if done:
        return done
    store = one_store(caller)
    number = next_number(caller, "LS", datetime.now(UTC))
    caller.db.execute(
        "INSERT INTO trips (id, business_id, store_id, number, vehicle, driver, note, user_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (body.id, caller.business_id, store, number, body.vehicle, body.driver, body.note, caller.user_id),
    )
    for document_id in sorted(set(body.bills)):
        lock(caller, document_id)
        bill = caller.db.execute(
            "SELECT d.number, p.address, p.phone, y.document_id AS delivery, e.kind AS state "
            "FROM documents d LEFT JOIN parties p ON p.id = d.party_id "
            "LEFT JOIN deliveries y ON y.document_id = d.id "
            "LEFT JOIN LATERAL (SELECT kind FROM delivery_events v WHERE v.document_id = d.id "
            "  ORDER BY v.seq DESC LIMIT 1) e ON true "
            "WHERE d.id = %s AND d.kind = 'sale' AND d.store_id = %s", (document_id, store),
        ).fetchone()
        if not bill:
            raise HTTPException(404, "A bill is not from this store")
        if bill["state"] in ("sent", "delivered"):
            raise HTTPException(409, f"{bill['number']} has already left")
        if not bill["delivery"]:
            add_delivery(caller, document_id, Delivery(
                address=bill["address"] or "Address not entered", phone=bill["phone"] or ""
            ))
        caller.db.execute(
            "INSERT INTO trip_bills VALUES (%s, %s, %s)", (body.id, caller.business_id, document_id)
        )
        take_step(caller, document_id, Step(kind="sent", person=body.driver))
    return {"id": body.id, "number": number}


@router.get("/api/trips/{trip_id}")
def trip(trip_id: UUID, caller: See):
    found = caller.db.execute(
        "SELECT t.id, t.number, t.at, t.vehicle, t.driver, t.note, s.name AS store, "
        "  s.address AS store_address, u.name AS made_by "
        "FROM trips t JOIN stores s ON s.id = t.store_id JOIN users u ON u.id = t.user_id "
        "WHERE t.id = %s", (trip_id,),
    ).fetchone()
    if not found:
        raise HTTPException(404, "No such trip")
    found["bills"] = caller.db.execute(
        f"SELECT y.* FROM ({LISTING}) y JOIN trip_bills b ON b.document_id = y.id "
        "WHERE b.trip_id = %s ORDER BY y.number", (trip_id,),
    ).fetchall()
    # What to put in the vehicle, by batch where the item has one.
    found["goods"] = caller.db.execute(
        "SELECT i.name, i.unit, i.rack, i.case_size, i.pack, coalesce(b.number, '') AS batch, "
        "  (-sum(m.qty))::bigint AS qty "
        "FROM stock_moves m JOIN items i ON i.id = m.item_id LEFT JOIN batches b ON b.id = m.batch_id "
        "WHERE m.kind = 'sale' AND m.document_id IN (SELECT document_id FROM trip_bills WHERE trip_id = %s) "
        "GROUP BY i.id, b.id ORDER BY i.rack = '', i.rack, i.name, b.number", (trip_id,),
    ).fetchall()
    return found


@router.post("/api/trips/{trip_id}/bills/{document_id}", status_code=204)
def settle(trip_id: UUID, document_id: UUID, body: Step, caller: Edit):
    """What happened at the customer's door, and the money the driver brought back."""
    if not caller.db.execute(
        "SELECT 1 FROM trip_bills b JOIN trips t ON t.id = b.trip_id "
        "WHERE b.trip_id = %s AND b.document_id = %s", (trip_id, document_id),
    ).fetchone():
        raise HTTPException(404, "This bill is not on the trip")
    take_step(caller, document_id, body)
