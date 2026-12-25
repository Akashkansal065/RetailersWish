"""What happens in the shops by itself: expenses that repeat, and messages to customers and owners.

python -m app.jobs once      runs everything that is due, for example from cron
python -m app.jobs forever   looks every 10 minutes, as the live setup does, and sends alerts to phones at once

It needs ADMIN_DATABASE_URL to find the shops, SECRETS_KEY to read keys, and PUBLIC_URL for links. Each shop's work runs in its own transaction
with the web server's limited role, so a mistake here cannot reach another shop.
"""

import os
import sys
import time
from collections.abc import Callable
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app import accounts, assets, automatic, employees, loyalty, members, money, push
from app.core import Caller, today
from app.db import act_as
from app.permissions import ALL

# Each returns how much it did. They run again and again, so each has to notice what is done already.
JOBS: dict[str, Callable[[Caller], int]] = {
    "repeating expenses": money.enter_repeating,
    "repeating entries": accounts.enter_journals,
    "equipment": assets.lose_value,
    "logins closed": employees.close_logins,
    "points expired": loyalty.expire_points,
    "member levels": members.raise_levels,
    "bills sent": automatic.send_bills,
    "dues reminded": automatic.remind_dues,
    "statements sent": automatic.send_statements,
    "refills reminded": automatic.remind_refills,
    "summaries sent": automatic.send_summaries,
    "low stock told": push.low_stock,
}


def caller_for(db: psycopg.Connection, business: UUID, user: UUID) -> Caller:
    """Acts as the shop's owner, who set these up or agreed to them."""
    db.execute("SET LOCAL ROLE retailerswish_app")
    act_as(db, business, user)
    return Caller(db, user, business, True, ALL, ALL, ALL, None, None, None)


def run(url: str) -> dict[str, int]:
    done: dict[str, int] = {}
    with psycopg.connect(url, autocommit=True, row_factory=dict_row) as db:
        shops = db.execute(
            "SELECT DISTINCT ON (b.id) b.id, u.id AS owner FROM businesses b "
            "JOIN subscriptions s ON s.business_id = b.id CROSS JOIN service_settings g "
            "JOIN users u ON u.business_id = b.id AND u.active JOIN roles r ON r.id = u.role_id AND r.is_owner "
            "WHERE s.state = 'active' AND (s.ends_on IS NULL OR s.ends_on + g.grace_days >= %s) ORDER BY b.id, u.id", (today(),)
        ).fetchall()
        for shop in shops:
            for name, job in JOBS.items():
                try:
                    with db.transaction():
                        done[name] = done.get(name, 0) + job(caller_for(db, shop["id"], shop["owner"]))
                except Exception as error:  # noqa: BLE001 - one shop's problem must not stop the others.
                    print(f"JOB FAILED: {name} for shop {shop['id']}: {error}", file=sys.stderr)
    return {name: count for name, count in done.items() if count}


def alerts_for(url: str, seconds: int) -> None:
    """Sends alerts to phones as soon as a request that wrote one is saved."""
    until = time.monotonic() + seconds
    with psycopg.connect(url, autocommit=True, row_factory=dict_row) as db:
        db.execute("LISTEN alerts")
        while (left := until - time.monotonic()) > 0:
            push.send_waiting(db)
            for _ in db.notifies(timeout=left, stop_after=1):
                pass


if __name__ == "__main__":
    if sys.argv[1:] not in (["once"], ["forever"]):
        sys.exit(__doc__)
    address = os.environ["ADMIN_DATABASE_URL"]
    while True:
        try:
            if done := run(address):
                print("Done", done, flush=True)
            if sys.argv[1] == "once":
                with psycopg.connect(address, autocommit=True, row_factory=dict_row) as last:
                    push.send_waiting(last)
                break
            alerts_for(address, 600)
        except psycopg.Error as error:
            if sys.argv[1] == "once":
                raise
            print(f"JOBS FAILED: {error}", file=sys.stderr)
            time.sleep(60)
