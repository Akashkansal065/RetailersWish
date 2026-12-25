"""Another item free, points that expire, levels by spending, turnover discounts, interest for paying late,
monthly charges and service contracts, commission as it was on the day, and a customer's own order number."""

from alembic import op

revision = "selling_more"
down_revision = "staff_more"

SCHEMA = r"""
ALTER TABLE offers
    DROP CONSTRAINT offers_kind_check,
    ADD CONSTRAINT offers_kind_check CHECK (kind IN
        ('percent', 'price', 'buy_get', 'combo', 'bill_percent', 'bill_amount', 'other_free')),
    ADD COLUMN gift_id uuid,  -- the other item
    ADD FOREIGN KEY (business_id, gift_id) REFERENCES items (business_id, id),
    ADD CHECK ((kind = 'other_free') = (gift_id IS NOT NULL));
ALTER TABLE items
    ADD COLUMN discount_limit smallint CHECK (discount_limit BETWEEN 0 AND 100),  -- percent, or null for the shop's
    ADD COLUMN no_commission boolean NOT NULL DEFAULT false;
GRANT UPDATE (discount_limit, no_commission) ON items TO retailerswish_app;
ALTER TABLE documents
    ADD COLUMN commission_bp integer,                   -- of the salesperson on that day, or null for older bills
    ADD COLUMN party_ref text NOT NULL DEFAULT '';      -- the customer's own order number
ALTER TABLE sale_orders ADD COLUMN party_ref text NOT NULL DEFAULT '';
ALTER TABLE point_entries
    DROP CONSTRAINT point_entries_kind_check,
    ADD CONSTRAINT point_entries_kind_check CHECK (kind IN ('earned', 'used', 'returned', 'correction', 'expired'));
ALTER TABLE businesses
    ADD COLUMN point_days integer CHECK (point_days BETWEEN 30 AND 3650),   -- or null when points never expire
    ADD COLUMN late_bp integer NOT NULL DEFAULT 0 CHECK (late_bp BETWEEN 0 AND 6000),  -- interest for a year
    ADD COLUMN late_free smallint NOT NULL DEFAULT 0 CHECK (late_free BETWEEN 0 AND 365);  -- days after the due day
GRANT UPDATE (point_days, late_bp, late_free) ON businesses TO retailerswish_app;
ALTER TABLE member_levels ADD COLUMN spend bigint CHECK (spend > 0);  -- in 12 months, and then the level comes by itself
GRANT UPDATE (spend) ON member_levels TO retailerswish_app;
ALTER TABLE work_steps
    DROP CONSTRAINT work_steps_state_check,
    ADD CONSTRAINT work_steps_state_check CHECK (state IN
        ('received', 'working', 'waiting', 'sent', 'ready', 'given_back', 'cancelled'));  -- sent to the maker

-- A charge that comes back, such as rent for a water cooler or a service contract.
CREATE TABLE contracts (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    party_id    uuid NOT NULL,
    item_id     uuid NOT NULL,
    qty         bigint NOT NULL CHECK (qty > 0),
    price       bigint NOT NULL CHECK (price >= 0),
    every       smallint NOT NULL CHECK (every BETWEEN 1 AND 60),  -- months
    next_on     date NOT NULL,
    ends        date,
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
GRANT SELECT, INSERT, UPDATE (price, next_on, ends, note) ON contracts TO retailerswish_app;
CREATE TABLE contract_visits (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    contract_id uuid NOT NULL,
    due         date NOT NULL,
    done_on     date,
    FOREIGN KEY (business_id, contract_id) REFERENCES contracts (business_id, id)
);
CREATE INDEX ON contract_visits (business_id, contract_id);
GRANT SELECT, INSERT, UPDATE (due, done_on) ON contract_visits TO retailerswish_app;

-- A discount for what a customer bought over some months.
CREATE TABLE rebates (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    starts      date NOT NULL,
    ends        date NOT NULL CHECK (ends >= starts),
    scope       text NOT NULL CHECK (scope IN ('category', 'brand', 'all')),
    scope_name  text NOT NULL DEFAULT '',
    slabs       jsonb NOT NULL,  -- [[from this amount in paise, hundredths of a percent], ...]
    UNIQUE (business_id, id)
);
GRANT SELECT, INSERT, DELETE ON rebates TO retailerswish_app;
CREATE TABLE rebates_given (
    business_id uuid NOT NULL,
    rebate_id   uuid NOT NULL,
    party_id    uuid NOT NULL,
    entry_id    uuid PRIMARY KEY REFERENCES party_entries (id),
    FOREIGN KEY (business_id, rebate_id) REFERENCES rebates (business_id, id),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id)
);
GRANT SELECT, INSERT ON rebates_given TO retailerswish_app;

CREATE TABLE late_interest (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    document_id uuid NOT NULL,
    until       date NOT NULL,   -- the days up to here are paid for
    amount      bigint NOT NULL CHECK (amount > 0),
    user_id     uuid NOT NULL,
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON late_interest (business_id, document_id);
GRANT SELECT, INSERT ON late_interest TO retailerswish_app;
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in ("contracts", "contract_visits", "rebates", "rebates_given", "late_interest"):
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
    for table in ("contracts", "contract_visits", "rebates"):
        run(f"CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION log_change()")
    for table in ("rebates_given", "late_interest"):
        run(f"CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()")
