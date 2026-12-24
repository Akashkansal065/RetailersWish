"""Several stores: what each person may see, and moving stock between stores.

Items, prices, customers, suppliers and dues belong to the whole business. Stock,
documents, money and cash closings belong to one store. While app.store_id is set,
the database shows and accepts only that store's rows, so no query can forget it.
"""

from alembic import op

revision = "0003"
down_revision = "0002"

ONE_STORE = ["counters", "documents", "stock_moves", "money_entries", "cash_closings"]
LEDGERS = ["transfers", "transfer_lines", "transfer_receipts", "transfer_receipt_lines"]

SCHEMA = r"""
-- Empty means every store of the business.
CREATE FUNCTION current_store() RETURNS uuid
LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.store_id', true), '')::uuid $$;

GRANT INSERT (business_id, name, address) ON stores TO retailerswish_app;

-- Someone with a store works only there. Without one they work in every store.
ALTER TABLE users
    ADD COLUMN store_id uuid,
    ADD FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id);
GRANT UPDATE (store_id) ON users TO retailerswish_app;

-- A device that moves to another store gets a new number series there.
ALTER TABLE counters
    DROP CONSTRAINT counters_business_id_device_id_name_key,
    ADD UNIQUE (business_id, device_id, store_id, name);

-- Stock leaves one store when a transfer is sent and reaches the other when it is
-- received. In between it is on the way.
CREATE TABLE transfers (
    id           uuid PRIMARY KEY,
    business_id  uuid NOT NULL,
    number       text NOT NULL,
    from_store   uuid NOT NULL,
    to_store     uuid NOT NULL,
    note         text NOT NULL DEFAULT '',
    user_id      uuid NOT NULL,
    at           timestamptz NOT NULL DEFAULT now(),
    request_hash bytea NOT NULL,
    CHECK (from_store <> to_store),
    UNIQUE (business_id, id),
    UNIQUE (business_id, number),
    FOREIGN KEY (business_id, from_store) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, to_store) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON transfers (business_id, at);

CREATE TABLE transfer_lines (
    business_id uuid NOT NULL,
    transfer_id uuid NOT NULL,
    line        integer NOT NULL,
    item_id     uuid NOT NULL,
    name        text NOT NULL,
    hsn         text NOT NULL,
    unit        text NOT NULL,
    qty         bigint NOT NULL CHECK (qty > 0),
    cost        bigint,                      -- of one unit when it was sent, if known
    PRIMARY KEY (transfer_id, line),
    FOREIGN KEY (business_id, transfer_id) REFERENCES transfers (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);

-- How a transfer ended: received by the other store, or cancelled and put back.
CREATE TABLE transfer_receipts (
    transfer_id uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    cancelled   boolean NOT NULL,
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, transfer_id) REFERENCES transfers (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);

CREATE TABLE transfer_receipt_lines (
    business_id uuid NOT NULL,
    transfer_id uuid NOT NULL,
    line        integer NOT NULL,
    qty         bigint NOT NULL CHECK (qty >= 0),
    PRIMARY KEY (transfer_id, line),
    FOREIGN KEY (transfer_id, line) REFERENCES transfer_lines (transfer_id, line),
    FOREIGN KEY (business_id, transfer_id) REFERENCES transfers (business_id, id)
);

ALTER TABLE stock_moves
    ADD COLUMN transfer_id uuid,
    ADD FOREIGN KEY (business_id, transfer_id) REFERENCES transfers (business_id, id),
    DROP CONSTRAINT stock_moves_kind_check,
    ADD CONSTRAINT stock_moves_kind_check CHECK (kind IN (
        'opening', 'adjustment', 'sale', 'sale_return', 'purchase', 'purchase_return',
        'transfer_out', 'transfer_in'));
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in LEDGERS:
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
        run(f"GRANT SELECT, INSERT ON {table} TO retailerswish_app")
        run(
            f"CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()"
        )
    for table in ONE_STORE:
        run(
            f"CREATE POLICY own_store ON {table} AS RESTRICTIVE "
            "USING (current_store() IS NULL OR store_id = current_store())"
        )
    run(
        "CREATE POLICY own_store ON transfers AS RESTRICTIVE "
        "USING (current_store() IS NULL OR current_store() IN (from_store, to_store))"
    )
