"""Forgets personal data when nobody needs it any more, as section 8(7) of the Digital Personal
Data Protection Act asks. The nightly job runs this after a good backup.

python -m app.forget

It needs ADMIN_DATABASE_URL. Rows stay where the accounts need them, and lose the person's
details. How long things are kept:

- Bills with names: the shop's own choice, at least 8 years, because of GST law.
- Prescriptions: the shop's own choice, at least 3 years, because of the Drugs Rules.
- Customers without dues who stay away: the shop's own choice, 3 years unless it changes that.
- Customers who asked to be erased: a year after their last bill or payment, because rule
  8(3) of 2025 asks everyone to keep personal data and logs for one year.
- Online orders and logs: one year.

It also carries out the clean starts that owners asked for, see app/clean_start.py.
"""

import os
import sys

import psycopg
from psycopg import sql

from app import clean_start

GONE = "Erased"

LAST_SEEN = """greatest(p.created_at,
    (SELECT max(at) FROM party_entries x WHERE x.party_id = p.id),
    (SELECT max(at) FROM documents x WHERE x.party_id = p.id),
    (SELECT max(at) FROM sale_orders x WHERE x.party_id = p.id),
    (SELECT max(at) FROM point_entries x WHERE x.party_id = p.id),
    (SELECT max(at) FROM crate_moves x WHERE x.party_id = p.id),
    (SELECT max(at) FROM field_visits x WHERE x.party_id = p.id),
    (SELECT max(at) FROM field_collections x WHERE x.party_id = p.id))"""

# Each has a name for the report, and one or more statements.
STEPS: list[tuple[str, list[str]]] = [
    ("customers", [
        f"""CREATE TEMP TABLE leaving ON COMMIT DROP AS
        SELECT p.id FROM parties p JOIN businesses b ON b.id = p.business_id
        WHERE p.erased_at IS NULL
          AND (p.erase_on <= current_date OR (p.kind = 'customer' AND p.gstin IS NULL AND p.erase_on IS NULL
               AND {LAST_SEEN} < now() - make_interval(years => b.keep_customers)))
          AND coalesce((SELECT sum(amount) FROM party_entries e WHERE e.party_id = p.id), 0) = 0
          AND coalesce((SELECT sum(deposit) FROM crate_moves m WHERE m.party_id = p.id), 0) = 0
          AND NOT EXISTS (SELECT FROM cheques c WHERE c.party_id = p.id AND c.state = 'waiting')
          AND NOT EXISTS (SELECT FROM contracts c WHERE c.party_id = p.id AND (c.ends IS NULL OR c.ends >= current_date))""",
        """UPDATE change_log c SET
             before = c.before - '{name,phone,gstin,address,city,pincode,drug_licence,birthday}'::text[],
             after = c.after - '{name,phone,gstin,address,city,pincode,drug_licence,birthday}'::text[]
           FROM leaving l WHERE c.table_name = 'parties' AND c.row_id = l.id""",
        f"""UPDATE sale_orders o SET party_name = '{GONE}', phone = '', address = '', note = ''
            FROM leaving l WHERE o.party_id = l.id""",
        "UPDATE deliveries d SET phone = '' FROM documents x, leaving l WHERE x.id = d.document_id AND x.party_id = l.id",
        "UPDATE party_entries e SET note = '' FROM leaving l WHERE e.party_id = l.id",
        "DELETE FROM customer_contacts x USING leaving l WHERE x.party_id = l.id",
        f"UPDATE work_orders w SET party_name = '{GONE}', phone = '', wanted = '', measures = '[]' FROM leaving l WHERE w.party_id = l.id",
        "UPDATE crate_moves m SET note = '' FROM leaving l WHERE m.party_id = l.id",
        "UPDATE cheques c SET number = '', bank = '', note = '' FROM leaving l WHERE c.party_id = l.id",
        "UPDATE contracts c SET note = '' FROM leaving l WHERE c.party_id = l.id",
        """DELETE FROM change_log c USING leaving l, cheques q WHERE c.table_name = 'cheques' AND c.row_id = q.id AND q.party_id = l.id""",
        """DELETE FROM change_log c USING leaving l, contracts q WHERE c.table_name = 'contracts' AND c.row_id = q.id AND q.party_id = l.id""",
        "UPDATE instalment_plans i SET note = '' FROM leaving l WHERE i.party_id = l.id",
        "UPDATE approval_steps s SET note = '' FROM approvals a, leaving l WHERE s.approval_id = a.id AND a.party_id = l.id",
        f"UPDATE approvals a SET text = '{GONE}', note = '' FROM leaving l WHERE a.party_id = l.id",
        "UPDATE field_visits v SET note = '' FROM leaving l WHERE v.party_id = l.id",
        f"""UPDATE parties p SET name = '{GONE}', phone = '', gstin = NULL, address = '', city = '', pincode = '',
              drug_licence = '', birthday = '', active = false, erased_at = now() FROM leaving l WHERE p.id = l.id""",
    ]),
    ("online orders", [
        f"""UPDATE online_orders SET name = '{GONE}', phone = '', address = '', note = ''
            WHERE at < now() - interval '1 year' AND name <> '{GONE}'""",
    ]),
    ("customer orders and quotations", [
        f"""UPDATE sale_orders SET party_name = '{GONE}', phone = '', address = '', note = ''
            WHERE at < now() - interval '3 years' AND (party_name NOT IN ('', '{GONE}') OR phone <> '' OR address <> '')""",
        ("UPDATE deliveries d SET phone = '' FROM documents x WHERE x.id = d.document_id AND d.phone <> '' "
        "AND x.at < now() - interval '1 year'"),
    ]),
    ("repairs and alterations", [
        """UPDATE change_log c SET before = c.before - '{party_name,phone,wanted,measures}'::text[],
             after = c.after - '{party_name,phone,wanted,measures}'::text[]
           FROM work_orders w WHERE c.table_name = 'work_orders' AND c.row_id = w.id AND w.at < now() - interval '3 years'""",
        f"""UPDATE work_orders SET party_name = '{GONE}', phone = '', wanted = '', measures = '[]'
            WHERE at < now() - interval '3 years' AND party_name <> '{GONE}'""",
    ]),
    ("places of visits", [
        "UPDATE field_visits SET lat = NULL, lng = NULL, within = NULL WHERE lat IS NOT NULL AND at < now() - interval '1 year'",
    ]),
    ("prescriptions", [
        f"""UPDATE prescriptions r SET patient = '{GONE}', patient_address = '', phone = '', doctor = '{GONE}',
              doctor_reg = '', doctor_address = '', guardian = '', guardian_proof = ''
            FROM documents d JOIN businesses b ON b.id = d.business_id
            WHERE d.id = r.document_id AND r.patient <> '{GONE}' AND d.at < now() - make_interval(years => b.keep_rx)""",
    ]),
    ("bills", [
        f"""UPDATE deliveries v SET address = '{GONE}', phone = '' FROM documents d JOIN businesses b ON b.id = d.business_id
            WHERE d.id = v.document_id AND v.address <> '{GONE}' AND d.at < now() - make_interval(years => b.keep_bills)""",
        f"""UPDATE vouchers v SET party_name = '{GONE}' FROM businesses b WHERE b.id = v.business_id
              AND v.party_name NOT IN ('', '{GONE}') AND v.at < now() - make_interval(years => b.keep_bills)""",
        f"""UPDATE documents d SET party_name = '{GONE}', party_gstin = NULL, note = '' FROM businesses b
            WHERE b.id = d.business_id AND d.kind LIKE 'sale%' AND d.party_name NOT IN ('', '{GONE}')
              AND d.at < now() - make_interval(years => b.keep_bills)""",
    ]),
    ("former staff", [
        "DELETE FROM clockings WHERE at < now() - interval '3 years'",
        """DELETE FROM change_log c USING employees e, leave_requests r WHERE c.table_name = 'leave_requests' AND c.row_id = r.id
             AND r.employee_id = e.id AND e.left_on < current_date - interval '3 years'""",
        """DELETE FROM leave_requests r USING employees e WHERE r.employee_id = e.id AND e.left_on < current_date - interval '3 years'""",
        """DELETE FROM change_log c USING employees e, staff_things t WHERE c.table_name = 'staff_things' AND c.row_id = t.id
             AND t.employee_id = e.id AND e.left_on < current_date - interval '3 years'""",
        """DELETE FROM staff_things t USING employees e WHERE t.employee_id = e.id AND e.left_on < current_date - interval '3 years'""",
        """UPDATE pay_terms t SET pay_to = '' FROM employees e WHERE e.id = t.employee_id AND t.pay_to <> ''
             AND e.left_on < current_date - interval '1 year'""",
        """UPDATE change_log c SET before = c.before - '{name,phone,title,uan,esi_number,pan}'::text[],
             after = c.after - '{name,phone,title,uan,esi_number,pan}'::text[]
           FROM employees e JOIN businesses b ON b.id = e.business_id WHERE c.table_name = 'employees'
             AND c.row_id = e.id AND e.erased_at IS NULL AND e.left_on < current_date - make_interval(years => b.keep_bills)""",
        f"""UPDATE employees e SET name = '{GONE}', phone = '', title = '', uan = '', esi_number = '', pan = '', erased_at = now() FROM businesses b
            WHERE b.id = e.business_id AND e.erased_at IS NULL
              AND e.left_on < current_date - make_interval(years => b.keep_bills)""",
        f"""UPDATE users u SET name = '{GONE}' FROM businesses b WHERE b.id = u.business_id AND u.name <> '{GONE}'
              AND u.removed_at < now() - make_interval(years => b.keep_bills)""",
    ]),
    ("privacy requests", [
        f"""UPDATE privacy_requests r SET name = '{GONE}', phone = '', email = '', text = ''
            WHERE name <> '{GONE}' AND at < now() - interval '3 years'""",
    ]),
    ("our invoices to shops", [
        f"""UPDATE plan_payments SET invoice = jsonb_set(invoice, '{{buyer}}', '{{"name": "{GONE}", "gstin": null,
              "state_code": "", "address": ""}}') WHERE paid_at < now() - interval '9 years'
            AND invoice #>> '{{buyer,name}}' <> '{GONE}'""",
    ]),
    ("log entries", [
        "DELETE FROM assistant_uses WHERE at < now() - interval '1 year'",
        "DELETE FROM sent_messages WHERE at < now() - interval '1 year'",
        "DELETE FROM bill_links WHERE at < now() - interval '1 year'",
        "DELETE FROM statement_links l WHERE at < now() - interval '1 year' AND NOT EXISTS (SELECT FROM supplier_links s WHERE s.token = l.token)",
        "DELETE FROM sign_ins WHERE at < now() - interval '1 year'",
        "DELETE FROM sign_ups WHERE at < now() - interval '1 year'",
        "DELETE FROM error_log WHERE at < now() - interval '1 year'",
        "DELETE FROM access_log WHERE at < now() - interval '1 year'",
        ("DELETE FROM change_log c USING businesses b WHERE b.id = c.business_id "
        "AND c.at < now() - make_interval(years => b.keep_bills)"),
        ("DELETE FROM ticket_messages m USING tickets t WHERE t.id = m.ticket_id AND t.state = 'closed' "
        "AND t.changed_at < now() - interval '3 years'"),
        "DELETE FROM tickets WHERE state = 'closed' AND changed_at < now() - interval '3 years'",
    ]),
]

# What stays of a shop whose data was erased: that it was here, what it agreed to, and what it
# paid, because our own invoices have to be kept as well.
KEPT = {"businesses", "subscriptions", "plan_payments", "agreements"}


def empty(db: psycopg.Connection, tables: set[str], shop) -> None:
    """Take a shop's rows out of these tables. They point to each other, so go around until each one is free to go."""
    while tables:
        held = set()
        for table in sorted(tables):
            try:
                with db.transaction():
                    db.execute(sql.SQL("DELETE FROM {} WHERE business_id = %s").format(sql.Identifier(table)), (shop,))
            except psycopg.errors.ForeignKeyViolation:
                held.add(table)
        if held == tables:
            raise RuntimeError(f"Could not erase a shop. These still point to each other: {', '.join(sorted(held))}")
        tables = held


def start_clean(db: psycopg.Connection, request, shop) -> bool:
    """Take away what a shop entered while it practised, unless it came into real use since it asked."""
    if why := db.execute(clean_start.REAL, (shop,)).fetchone()[0]:
        db.execute("UPDATE clean_starts SET cancelled_at = now(), problem = %s WHERE id = %s", (why, request))
        return False
    empty(db, set(clean_start.GOES), shop)
    db.execute("UPDATE items SET avg_cost = NULL WHERE business_id = %s", (shop,))
    db.execute("UPDATE parties SET member_until = NULL WHERE business_id = %s", (shop,))
    db.execute("UPDATE clean_starts SET done_at = now() WHERE id = %s", (request,))
    db.execute("UPDATE businesses SET cleaned_at = now() WHERE id = %s", (shop,))
    return True


def erase_shop(db: psycopg.Connection, shop) -> None:
    tables = {name for (name,) in db.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid "
        "WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace AND a.attname = 'business_id' "
        "AND NOT a.attisdropped"
    )} - KEPT
    empty(db, tables, shop)
    db.execute(
        f"UPDATE businesses SET name = '{GONE} shop', gstin = NULL, gst_scheme = 'unregistered', phone = '', "
        "  code = 'erased-' || left(replace(id::text, '-', ''), 30), bill_footer = '', upi_id = '', online = 'off', "
        "  online_note = '', privacy_name = '', privacy_phone = '', privacy_email = '' WHERE id = %s", (shop,))
    db.execute(
        "UPDATE subscriptions SET contact_phone = '', contact_email = '', erase_on = NULL, reason = 'Data erased' "
        "WHERE business_id = %s", (shop,))


def run(url: str) -> dict[str, int]:
    """Each step is saved by itself, so one problem does not hold back the others."""
    done: dict[str, int] = {}
    with psycopg.connect(url, autocommit=True) as db:
        for name, statements in STEPS:
            with db.transaction():
                db.execute("SELECT set_config('app.forgetting', 'on', true)")
                for statement in statements:
                    done[name] = max(done.get(name, 0), db.execute(statement).rowcount)
        shops = db.execute(
            "SELECT business_id FROM subscriptions WHERE state = 'closed' AND erase_on <= current_date").fetchall()
        for (shop,) in shops:
            with db.transaction():
                db.execute("SELECT set_config('app.forgetting', 'on', true)")
                erase_shop(db, shop)
        done["closed shops"] = len(shops)
        for request, shop in db.execute(
            "SELECT id, business_id FROM clean_starts WHERE cancelled_at IS NULL AND done_at IS NULL").fetchall():
            with db.transaction():
                db.execute("SELECT set_config('app.forgetting', 'on', true)")
                done["clean starts"] = done.get("clean starts", 0) + start_clean(db, request, shop)
    return {name: count for name, count in done.items() if count > 0}


if __name__ == "__main__":
    if len(sys.argv) != 1:
        sys.exit(__doc__)
    print("Forgot", run(os.environ["ADMIN_DATABASE_URL"]) or "nothing: all of it is still needed")
