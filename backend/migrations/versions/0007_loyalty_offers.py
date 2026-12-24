"""Loyalty points, offers, wholesale prices and credit limits."""

from alembic import op

revision = "0007"
down_revision = "0006"

LEDGERS = ["point_entries", "offer_items", "document_offers"]

SCHEMA = r"""
ALTER TABLE businesses
    ADD COLUMN point_spend bigint NOT NULL DEFAULT 0 CHECK (point_spend >= 0),  -- paise for one point, 0 is off
    ADD COLUMN point_value bigint NOT NULL DEFAULT 100 CHECK (point_value > 0); -- paise that a point pays
GRANT UPDATE (point_spend, point_value) ON businesses TO retailerswish_app;

ALTER TABLE items
    ADD COLUMN wholesale_price bigint CHECK (wholesale_price >= 0),
    -- Anyone who buys this many gets the wholesale price. Without it, only wholesale customers do.
    ADD COLUMN wholesale_qty bigint CHECK (wholesale_qty > 0);
GRANT UPDATE (wholesale_price, wholesale_qty) ON items TO retailerswish_app;

ALTER TABLE parties
    ADD COLUMN wholesale boolean NOT NULL DEFAULT false,
    ADD COLUMN credit_limit bigint CHECK (credit_limit >= 0);  -- null means no limit
GRANT UPDATE (wholesale, credit_limit) ON parties TO retailerswish_app;

-- What each customer earned and used. The balance is the sum.
CREATE TABLE point_entries (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    party_id    uuid NOT NULL,
    points      bigint NOT NULL,
    amount      bigint NOT NULL DEFAULT 0,  -- the part of a bill that used points paid, in paise
    kind        text NOT NULL CHECK (kind IN ('earned', 'used', 'returned', 'correction')),
    document_id uuid,
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON point_entries (business_id, party_id) INCLUDE (points);
CREATE INDEX ON point_entries (business_id, document_id) WHERE document_id IS NOT NULL;

-- The terms of an offer never change, so an old bill can always be explained.
CREATE TABLE offers (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    kind        text NOT NULL CHECK (kind IN
        ('percent', 'price', 'buy_get', 'combo', 'bill_percent', 'bill_amount')),
    scope       text NOT NULL CHECK (scope IN ('items', 'category', 'brand', 'all')),
    scope_name  text NOT NULL DEFAULT '',
    value       bigint NOT NULL CHECK (value >= 0),  -- hundredths of a percent, or paise
    buy         integer NOT NULL DEFAULT 0 CHECK (buy >= 0),
    get         integer NOT NULL DEFAULT 0 CHECK (get >= 0),
    spend       bigint NOT NULL DEFAULT 0 CHECK (spend >= 0),
    starts      date NOT NULL,
    ends        date,
    active      boolean NOT NULL DEFAULT true,
    UNIQUE (business_id, id),
    CHECK (ends >= starts),
    CHECK (kind <> 'buy_get' OR (buy > 0 AND get > 0))
);
CREATE TABLE offer_items (
    business_id uuid NOT NULL,
    offer_id    uuid NOT NULL,
    item_id     uuid NOT NULL,
    qty         bigint NOT NULL CHECK (qty > 0),  -- how many go into one combo
    PRIMARY KEY (offer_id, item_id),
    FOREIGN KEY (business_id, offer_id) REFERENCES offers (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
CREATE TABLE document_offers (
    business_id uuid NOT NULL,
    document_id uuid NOT NULL,
    offer_id    uuid NOT NULL,
    amount      bigint NOT NULL CHECK (amount > 0),
    PRIMARY KEY (document_id, offer_id),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, offer_id) REFERENCES offers (business_id, id)
);
CREATE INDEX ON document_offers (business_id, offer_id);

ALTER TABLE offers ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON offers USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (name, ends, active) ON offers TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON offers
    FOR EACH ROW EXECUTE FUNCTION log_change();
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
