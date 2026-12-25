"""Sums of finished months, so that the accounts stay fast, alerts on phones, a list of packed goods, and returns between connected shops."""

from alembic import op

revision = "in_daily_use"
down_revision = "linked_shops"

# Tables that the view "postings" reads, and the moment that decides the month of a new row.
POSTED = {
    "documents": "x.at", "money_entries": "x.at", "party_entries": "x.at", "voucher_entries": "x.at", "point_entries": "x.at",
    "cash_closings": "x.at", "journals": "x.at", "payslips": "x.at", "staff_entries": "x.at", "crate_moves": "x.at",
    "receipts": "x.at", "receipt_ends": "x.at", "transfers": "x.at", "transfer_receipts": "x.at",
    "payslip_cancels": "(SELECT p.at FROM payslips p WHERE p.id = x.payslip_id)",
    "credit_reversals": "(x.day + time '12:00') AT TIME ZONE 'Asia/Kolkata'",
}

SCHEMA = r"""
-- The sum of each account for a month that is over, taken from "postings" when somebody first asks. A row that
-- comes in later for such a month takes its sums away again. The month 1900-01-01 stands for everything before the
-- month in which the shop was opened here. Whoever changes "postings" has to empty this table.
CREATE TABLE account_months (
    business_id uuid NOT NULL REFERENCES businesses,
    month       date NOT NULL,
    amounts     jsonb NOT NULL,
    PRIMARY KEY (business_id, month)
);
GRANT SELECT, INSERT ON account_months TO retailerswish_app;

CREATE FUNCTION forget_account_months() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE one record;
BEGIN
    FOR one IN EXECUTE format(
        'SELECT DISTINCT x.business_id, date_trunc(''month'', %1$s AT TIME ZONE ''Asia/Kolkata'')::date AS month FROM changed x '
        'WHERE %1$s < date_trunc(''month'', now() AT TIME ZONE ''Asia/Kolkata'') AT TIME ZONE ''Asia/Kolkata''', '(' || TG_ARGV[0] || ')')
    LOOP
        -- Waits for a request that is adding up right now, and makes later ones wait for this row. See app/accounts.py.
        PERFORM pg_advisory_xact_lock_shared(hashtextextended(one.business_id || ':account months', 0));
        DELETE FROM account_months m USING businesses b WHERE m.business_id = one.business_id AND b.id = m.business_id
            AND (m.month = one.month OR (m.month = '1900-01-01' AND one.month < date_trunc('month', b.created_at AT TIME ZONE 'Asia/Kolkata')));
    END LOOP;
    RETURN NULL;
END $$;

-- What the stock from before this software was worth. Its cost can become known later, so it is never kept in the sums.
CREATE INDEX ON stock_moves (business_id, at) WHERE kind = 'opening';

-- A browser that shows alerts, for as long as its person is signed in there. See app/push.py.
CREATE TABLE push_devices (
    endpoint    text PRIMARY KEY,       -- its address at a push service
    business_id uuid NOT NULL,
    session_id  uuid NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    p256dh      text NOT NULL,          -- for encrypting to this browser
    auth        text NOT NULL,
    server_key  text NOT NULL,          -- the key of ours that it agreed to
    kinds       text[] NOT NULL,
    at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON push_devices (business_id);
CREATE INDEX ON push_devices (session_id);
GRANT SELECT, INSERT, DELETE ON push_devices TO retailerswish_app;

CREATE FUNCTION forget_push_device(p_endpoint text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$ DELETE FROM push_devices WHERE endpoint = p_endpoint $$;
REVOKE EXECUTE ON FUNCTION forget_push_device FROM public;
GRANT EXECUTE ON FUNCTION forget_push_device TO retailerswish_app;

-- What app/jobs.py has to send. It is gone a moment later.
CREATE TABLE alerts (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses,
    store_id    uuid,
    kind        text NOT NULL,
    title       text NOT NULL,
    body        text NOT NULL,
    page        text NOT NULL,
    at          timestamptz NOT NULL DEFAULT now()
);
GRANT INSERT ON alerts TO retailerswish_app;
CREATE FUNCTION wake_jobs() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN PERFORM pg_notify('alerts', ''); RETURN NULL; END $$;
CREATE TRIGGER wake_jobs AFTER INSERT ON alerts FOR EACH STATEMENT EXECUTE FUNCTION wake_jobs();

-- Items whose low stock was told already, until they have enough again.
CREATE TABLE low_told (
    item_id     uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
GRANT SELECT, INSERT, DELETE ON low_told TO retailerswish_app;

-- Goods that a connected shop sends back, in the supplier's shop. See app/linked_returns.py.
CREATE TABLE returns_sent (
    id          uuid PRIMARY KEY,        -- the credit note gets it as well
    business_id uuid NOT NULL,
    party_id    uuid NOT NULL,
    bill_id     uuid NOT NULL,
    number      text NOT NULL,           -- of their own note
    note        text NOT NULL,
    lines       jsonb NOT NULL,          -- line of the bill, qty and serials
    at          timestamptz NOT NULL DEFAULT now(),
    refused_at  timestamptz,
    refused_by  uuid,
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, bill_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, refused_by) REFERENCES users (business_id, id)
);
CREATE INDEX returns_sent_waiting ON returns_sent (business_id, at) WHERE refused_at IS NULL;
GRANT SELECT, INSERT, UPDATE (refused_at, refused_by) ON returns_sent TO retailerswish_app;

-- What is printed on packed goods, for every shop. See app/products.py.
CREATE TABLE products (
    barcode     text PRIMARY KEY,
    name        text NOT NULL,
    brand       text NOT NULL DEFAULT '',
    unit        text NOT NULL DEFAULT 'PCS',
    hsn         text NOT NULL DEFAULT '',
    gst_bp      integer,                 -- not known, or in hundredths of a percent
    mrp         bigint,
    source      text NOT NULL CHECK (source IN ('team', 'shops')),
    changed_at  timestamptz NOT NULL DEFAULT now()
);
GRANT SELECT ON products TO retailerswish_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON products TO retailerswish_panel;
ALTER TABLE businesses ADD COLUMN share_products boolean NOT NULL DEFAULT true;
GRANT UPDATE (share_products) ON businesses TO retailerswish_app;
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in ("account_months", "push_devices", "alerts", "low_told", "returns_sent"):
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
    for table, moment in POSTED.items():
        quoted = moment.replace("'", "''")
        for event, side in [("INSERT", "NEW")] + ([("DELETE", "OLD")] if table == "credit_reversals" else []):
            run(f"CREATE TRIGGER forget_months_{event.lower()} AFTER {event} ON {table} REFERENCING {side} TABLE AS changed "
                f"FOR EACH STATEMENT EXECUTE FUNCTION forget_account_months('{quoted}')")


def downgrade():
    raise NotImplementedError("Restore a backup instead")
