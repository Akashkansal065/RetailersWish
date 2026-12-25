"""Attendance from a fingerprint or face device. The shop saves the device's log on a USB stick,
or as Excel or CSV, and adds the file here. The first time of a day is when someone came, and
the last one when they went."""

import re
from datetime import date, datetime, time, timedelta
from uuid import uuid5

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from app.core import IST, Caller, today
from app.employees import EditMarks
from app.sheets import read_file, read_rows

router = APIRouter()

HEADINGS = {"no", "acno", "id", "userid", "enrollno", "enrollnumber", "empcode", "employeecode", "empid", "employeeid", "pin", "code",
            "personnelid", "devicenumber", "ecode"}
DAYS = r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})|(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})"  # India writes the day before the month.
TIMES = r"(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?\s*([AaPp][Mm])?"


def moment_of(cells: list) -> datetime | None:
    """The date and time in a row, in one cell or in two."""
    for cell in cells:
        if isinstance(cell, datetime) and cell.time() != time(0):
            return cell.replace(microsecond=0, tzinfo=IST)
    text = " ".join(str(cell) for cell in cells)
    day, clock = re.search(rf"\b(?:{DAYS})", text), re.search(rf"\b{TIMES}", re.sub(r"\b00:00:00\b", "", text))
    if not day or not clock:
        return None
    year, month, number = (int(day[at]) for at in ((1, 2, 3) if day[1] else (6, 5, 4)))
    hour = int(clock[1])
    if clock[4]:
        hour = hour % 12 + (12 if clock[4].lower() == "pm" else 0)
    try:
        return datetime(year, month, number, hour, int(clock[2]), int(clock[3] or 0), tzinfo=IST)
    except ValueError:
        return None


def plain(number) -> str:
    """Devices write 7, 007 and 7.0 for the same person."""
    text = str(number).strip().removesuffix(".0")
    return text.lstrip("0") or text


def punches(data: bytes) -> list[tuple[str, datetime]]:
    if data.startswith(b"PK") or b"\t" not in data:
        rows = read_rows(data)
    else:  # The attlog.dat file that ZKTeco and eSSL devices write.
        rows = [line.split("\t") for line in data.decode("utf-8-sig", "replace").splitlines()]
    place, found = 0, []
    for row in rows:
        cells = ["" if cell is None else cell for cell in row]
        at = moment_of(cells)
        if at:
            if len(cells) > place and plain(cells[place]):
                found.append((plain(cells[place]), at))
            continue
        for column, cell in enumerate(cells):
            if re.sub(r"[^a-z]", "", str(cell).lower()) in HEADINGS:
                place = column
                break
    if not found:
        raise HTTPException(422, "No times were found. The file needs a column with the number of the person on the device, and the date and time")
    return found


@router.post("/api/attendance/device-file")
async def device_file(request: Request, caller: EditMarks):
    data = await read_file(request)
    return await run_in_threadpool(add_punches, caller, data)


def add_punches(caller: Caller, data: bytes) -> dict:
    """The same file twice changes nothing. Days without a mark become present, except days off."""
    people = {plain(row["device_number"]): row for row in caller.db.execute(
        "SELECT id, store_id, device_number, joined, left_on, weekly_off FROM employees WHERE device_number <> ''")}
    days: dict[tuple, list[datetime]] = {}
    unknown = set()
    for number, at in punches(data):
        person = people.get(number)
        if not person:
            unknown.add(number)
        elif person["joined"] <= at.date() <= min(person["left_on"] or date.max, today()):
            days.setdefault((number, at.date()), []).append(at)
    entries, marks = [], []
    for (number, day), times in days.items():
        person = people[number]
        entries.append((min(times), False, person))
        if max(times) - min(times) > timedelta(minutes=2):  # Many people press twice.
            entries.append((max(times), True, person))
        marks.append((person, day))
    marked = 0
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO clockings (id, business_id, employee_id, going, at) VALUES (%s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
            [(uuid5(person["id"], f"{at.isoformat()} {going}"), caller.business_id, person["id"], going, at) for at, going, person in entries])
    for person, day in sorted(marks, key=lambda one: (one[0]["id"], one[1])):
        if person["weekly_off"] == day.weekday():
            continue  # Work on a day off is paid on top, so a person decides.
        marked += caller.db.execute(
            "INSERT INTO attendance (business_id, employee_id, day, status, user_id) SELECT %(shop)s, %(person)s, %(day)s, 'present', %(user)s "
            "WHERE NOT EXISTS (SELECT FROM attendance WHERE employee_id = %(person)s AND day = %(day)s) "
            "AND NOT EXISTS (SELECT FROM holidays WHERE day = %(day)s AND (store_id IS NULL OR store_id = %(store)s)) "
            "AND NOT EXISTS (SELECT FROM payslips p WHERE p.employee_id = %(person)s AND p.month = date_trunc('month', %(day)s::date) "
            "  AND NOT EXISTS (SELECT FROM payslip_cancels c WHERE c.payslip_id = p.id))",
            {"shop": caller.business_id, "person": person["id"], "day": day, "user": caller.user_id, "store": person["store_id"]}).rowcount
    return {"days": len(days), "marked": marked, "unknown": sorted(unknown)[:50],
            "first": min((day for _, day in days), default=None), "last": max((day for _, day in days), default=None)}
