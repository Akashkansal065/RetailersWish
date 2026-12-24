"""Batches with expiry dates, serial numbers with warranty, and stock counts."""

from alembic import op

revision = "0008"
down_revision = "0007"

LEDGERS = ["serial_moves", "stock_counts", "stock_count_entries", "stock_count_ends"]

SCHEMA = r"""
ALTER TABLE items
    ADD COLUMN tracks_batches boolean NOT NULL DEFAULT false,
    ADD COLUMN tracks_serials boolean NOT NULL DEFAULT false,
    ADD COLUMN warranty_months integer NOT NULL DEFAULT 0 CHECK (warranty_months BETWEEN 0 AND 600);
GRANT UPDATE (tracks_batches, tracks_serials, warranty_months) ON items TO retailerswish_app;

-- Goods of one item that arrived together, or that carry their own MRP.
CREATE TABLE batches (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    item_id     uuid NOT NULL,
    number      text NOT NULL CHECK (number <> ''),
    expires     date,
    price       bigint CHECK (price >= 0),  -- null means the item's price
    mrp         bigint CHECK (mrp >= 0),
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
CREATE UNIQUE INDEX ON batches (business_id, item_id, lower(number));
ALTER TABLE batches ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON batches USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (number, expires, price, mrp) ON batches TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON batches
    FOR EACH ROW EXECUTE FUNCTION log_change();

ALTER TABLE stock_moves
    ADD COLUMN batch_id uuid,
    ADD COLUMN count_id uuid,
    ADD FOREIGN KEY (business_id, batch_id) REFERENCES batches (business_id, id);
CREATE INDEX ON stock_moves (business_id, batch_id) INCLUDE (qty) WHERE batch_id IS NOT NULL;
CREATE INDEX ON stock_moves (business_id, document_id) WHERE document_id IS NOT NULL;
CREATE INDEX ON stock_moves (business_id, transfer_id) WHERE transfer_id IS NOT NULL;

-- Where each numbered piece came from and went. The newest entry says if it is in stock.
CREATE TABLE serial_moves (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    item_id     uuid NOT NULL,
    number      text NOT NULL CHECK (number <> ''),
    came_in     boolean NOT NULL,
    document_id uuid,
    line        integer,
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON serial_moves (business_id, item_id, lower(number), seq);
CREATE INDEX ON serial_moves (business_id, lower(number));
CREATE INDEX ON serial_moves (business_id, document_id) WHERE document_id IS NOT NULL;

CREATE TABLE stock_counts (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    name        text NOT NULL,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
-- One scan or one typed quantity. What was counted of an item is the sum.
CREATE TABLE stock_count_entries (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    count_id    uuid NOT NULL,
    item_id     uuid NOT NULL,
    qty         bigint NOT NULL,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, count_id) REFERENCES stock_counts (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON stock_count_entries (business_id, count_id, item_id);
CREATE TABLE stock_count_ends (
    count_id    uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    cancelled   boolean NOT NULL,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, count_id) REFERENCES stock_counts (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
ALTER TABLE stock_moves
    ADD FOREIGN KEY (business_id, count_id) REFERENCES stock_counts (business_id, id);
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
    run(
        "CREATE POLICY own_store ON stock_counts AS RESTRICTIVE "
        "USING (current_store() IS NULL OR store_id = current_store())"
    )
