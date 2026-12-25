"""The GSTINs of a business. Most have one. A store in another state has its own, and then
every GSTIN files its own returns."""

from uuid import UUID

from fastapi import HTTPException

from app.core import Caller


def registrations(caller: Caller) -> list[dict]:
    """Each GSTIN with its state and its stores, that of the business first."""
    main = caller.db.execute("SELECT gstin, state_code FROM businesses").fetchone()
    found = {main["gstin"]: {**main, "main": True, "stores": [], "names": []}} if main["gstin"] else {}
    for row in caller.db.execute(
        "SELECT t.id, t.gstin, t.state_code, s.name FROM store_tax t JOIN stores s ON s.id = t.id WHERE t.gstin IS NOT NULL ORDER BY s.name"):
        one = found.setdefault(row["gstin"], {
            "gstin": row["gstin"], "state_code": row["state_code"], "main": False, "stores": [], "names": []})
        one["stores"].append(row["id"])
        one["names"].append(row["name"])
    return list(found.values())


def chosen(caller: Caller, gstin: str | None = None) -> dict | None:
    """The GSTIN that a return is for: the one asked for, else that of the store that is chosen, else
    that of the business. None when there is only one, because then everything belongs to it."""
    found = registrations(caller)
    if gstin and gstin not in [one["gstin"] for one in found]:
        raise HTTPException(404, "The business does not have this GSTIN")
    if len(found) < 2:
        return None
    return next((one for one in found if one["gstin"] == gstin), None) or next(
        (one for one in found if not gstin and caller.store in one["stores"]), found[0])


def of_store(caller: Caller, store: UUID) -> dict:
    return caller.db.execute("SELECT gstin, state_code FROM store_tax WHERE id = %s", (store,)).fetchone()
