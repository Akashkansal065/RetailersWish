"""E-invoices, e-way bills, UPI codes on bills, and a page where customers order."""

from alembic import op

revision = "0011"
down_revision = "0010"

LEDGERS = ["document_codes", "online_orders", "online_order_ends"]

SCHEMA = r"""
ALTER TABLE businesses
    ADD COLUMN upi_id text NOT NULL DEFAULT '',
    ADD COLUMN online text NOT NULL DEFAULT 'off' CHECK (online IN ('off', 'chosen', 'all')),
    ADD COLUMN online_note text NOT NULL DEFAULT '';
GRANT UPDATE (upi_id, online, online_note) ON businesses TO retailerswish_app;
ALTER TABLE items ADD COLUMN online boolean NOT NULL DEFAULT false;
GRANT UPDATE (online) ON items TO retailerswish_app;
-- The government's forms want the town and PIN code on their own.
ALTER TABLE stores ADD COLUMN city text NOT NULL DEFAULT '', ADD COLUMN pincode text NOT NULL DEFAULT '';
GRANT INSERT (city, pincode), UPDATE (city, pincode) ON stores TO retailerswish_app;
ALTER TABLE parties ADD COLUMN city text NOT NULL DEFAULT '', ADD COLUMN pincode text NOT NULL DEFAULT '';
GRANT UPDATE (city, pincode) ON parties TO retailerswish_app;

-- What the government's portals gave back for a document. The newest of a kind counts.
CREATE TABLE document_codes (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    document_id uuid NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('einvoice', 'eway')),
    number      text NOT NULL,             -- the IRN or the e-way bill number. Empty takes it back.
    ack         text NOT NULL DEFAULT '',
    day         date,
    qr          text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON document_codes (business_id, document_id, kind, seq);

CREATE TABLE online_orders (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    phone       text NOT NULL,
    address     text NOT NULL,
    note        text NOT NULL,
    lines       jsonb NOT NULL,            -- item_id, name, unit, qty and price when it was ordered
    total       bigint NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id)
);
CREATE INDEX ON online_orders (business_id, at);
CREATE TABLE online_order_ends (
    order_id    uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('taken', 'declined')),
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, order_id) REFERENCES online_orders (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);

-- Visitors have no sign-in, so this only answers for shops that opened their page.
CREATE FUNCTION find_online_shop(p_code text) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT id FROM businesses WHERE code = p_code AND online <> 'off'
$$;
REVOKE EXECUTE ON FUNCTION find_online_shop FROM PUBLIC;
GRANT EXECUTE ON FUNCTION find_online_shop TO retailerswish_app;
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
