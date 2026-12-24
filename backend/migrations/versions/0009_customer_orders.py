"""Quotations, customer orders, home delivery, salespeople, and services without stock."""

from alembic import op

revision = "0009"
down_revision = "0008"

LEDGERS = [
    "sale_orders", "sale_order_lines", "sale_order_ends", "deliveries", "delivery_events",
]

SCHEMA = r"""
ALTER TABLE items ADD COLUMN is_service boolean NOT NULL DEFAULT false;
GRANT UPDATE (is_service) ON items TO retailerswish_app;

CREATE TABLE salespeople (
    id            uuid PRIMARY KEY,
    business_id   uuid NOT NULL REFERENCES businesses (id),
    name          text NOT NULL,
    phone         text NOT NULL DEFAULT '',
    commission_bp integer NOT NULL DEFAULT 0 CHECK (commission_bp BETWEEN 0 AND 10000),
    active        boolean NOT NULL DEFAULT true,
    UNIQUE (business_id, id)
);
CREATE UNIQUE INDEX ON salespeople (business_id, lower(name));
ALTER TABLE salespeople ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON salespeople USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (name, phone, commission_bp, active) ON salespeople
    TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON salespeople
    FOR EACH ROW EXECUTE FUNCTION log_change();

CREATE TABLE sale_orders (
    id           uuid PRIMARY KEY,
    business_id  uuid NOT NULL,
    store_id     uuid NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('quote', 'order')),
    number       text NOT NULL,
    party_id     uuid,
    party_name   text NOT NULL DEFAULT '',
    phone        text NOT NULL DEFAULT '',
    due          date,                       -- ready by this day, or a quotation is valid until
    address      text NOT NULL DEFAULT '',   -- for home delivery
    note         text NOT NULL DEFAULT '',
    total        bigint NOT NULL,
    advance      bigint NOT NULL DEFAULT 0 CHECK (advance >= 0),
    salesperson_id uuid,
    user_id      uuid NOT NULL,
    at           timestamptz NOT NULL DEFAULT now(),
    request_hash bytea NOT NULL,
    UNIQUE (business_id, id),
    UNIQUE (business_id, number),
    CHECK (kind = 'quote' OR party_id IS NOT NULL),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, salesperson_id) REFERENCES salespeople (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON sale_orders (business_id, at);
CREATE TABLE sale_order_lines (
    business_id uuid NOT NULL,
    order_id    uuid NOT NULL,
    line        integer NOT NULL,
    item_id     uuid NOT NULL,
    name        text NOT NULL,
    hsn         text NOT NULL,
    unit        text NOT NULL,
    gst_bp      integer NOT NULL,
    qty         bigint NOT NULL CHECK (qty > 0),
    price       bigint NOT NULL CHECK (price >= 0),
    discount    bigint NOT NULL CHECK (discount >= 0),
    PRIMARY KEY (order_id, line),
    FOREIGN KEY (business_id, order_id) REFERENCES sale_orders (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
CREATE TABLE sale_order_ends (
    order_id    uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, order_id) REFERENCES sale_orders (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);

ALTER TABLE documents
    ADD COLUMN sale_order_id uuid,
    ADD COLUMN salesperson_id uuid,
    ADD COLUMN advance bigint NOT NULL DEFAULT 0 CHECK (advance >= 0),
    ADD FOREIGN KEY (business_id, sale_order_id) REFERENCES sale_orders (business_id, id),
    ADD FOREIGN KEY (business_id, salesperson_id) REFERENCES salespeople (business_id, id);
CREATE INDEX ON documents (business_id, sale_order_id) WHERE sale_order_id IS NOT NULL;

CREATE TABLE deliveries (
    document_id uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    address     text NOT NULL CHECK (address <> ''),
    phone       text NOT NULL DEFAULT '',
    due         date,
    UNIQUE (business_id, document_id),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id)
);
CREATE TABLE delivery_events (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    document_id uuid NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('sent', 'delivered', 'came_back')),
    person      text NOT NULL DEFAULT '',
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, document_id) REFERENCES deliveries (business_id, document_id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON delivery_events (business_id, document_id, seq);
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
        "CREATE POLICY own_store ON sale_orders AS RESTRICTIVE "
        "USING (current_store() IS NULL OR store_id = current_store())"
    )
