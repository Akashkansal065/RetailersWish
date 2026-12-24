"""Purchase orders: what was asked for, matched with the supplier bills that arrive."""

from alembic import op

revision = "0005"
down_revision = "0004"

LEDGERS = ["purchase_orders", "purchase_order_lines", "purchase_order_ends"]

SCHEMA = r"""
CREATE TABLE purchase_orders (
    id           uuid PRIMARY KEY,
    business_id  uuid NOT NULL,
    store_id     uuid NOT NULL,
    number       text NOT NULL,
    supplier_id  uuid NOT NULL,
    expected     date,                        -- when the goods should arrive
    note         text NOT NULL DEFAULT '',
    user_id      uuid NOT NULL,
    at           timestamptz NOT NULL DEFAULT now(),
    request_hash bytea NOT NULL,
    UNIQUE (business_id, id),
    UNIQUE (business_id, number),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, supplier_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON purchase_orders (business_id, at);

CREATE TABLE purchase_order_lines (
    business_id uuid NOT NULL,
    order_id    uuid NOT NULL,
    line        integer NOT NULL,
    item_id     uuid NOT NULL,
    name        text NOT NULL,
    unit        text NOT NULL,
    gst_bp      integer NOT NULL,
    qty         bigint NOT NULL CHECK (qty > 0),
    price       bigint CHECK (price >= 0),    -- agreed rate before tax, if any
    PRIMARY KEY (order_id, line),
    UNIQUE (order_id, item_id),
    FOREIGN KEY (business_id, order_id) REFERENCES purchase_orders (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
CREATE INDEX ON purchase_order_lines (business_id, item_id);

-- Someone decided that no more goods will come on this order.
CREATE TABLE purchase_order_ends (
    order_id    uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, order_id) REFERENCES purchase_orders (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);

ALTER TABLE documents
    ADD COLUMN order_id uuid,
    ADD FOREIGN KEY (business_id, order_id) REFERENCES purchase_orders (business_id, id);
CREATE INDEX ON documents (business_id, order_id) WHERE order_id IS NOT NULL;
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
        "CREATE POLICY own_store ON purchase_orders AS RESTRICTIVE "
        "USING (current_store() IS NULL OR store_id = current_store())"
    )
