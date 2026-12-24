"""Medical stores and distributors: prescriptions, loose tablets, free goods, price
lists, beats, field orders, and loading sheets."""

from alembic import op

revision = "0014"
down_revision = "0011"

EDITED = ["price_lists", "price_list_items", "beats"]
LEDGERS = [
    "prescriptions", "refill_calls", "field_visits", "field_collections", "field_collection_ends",
    "trips", "trip_bills",
]

SCHEMA = r"""
-- A pharmacy wholesaler is both.
ALTER TABLE businesses
    ADD COLUMN medical boolean NOT NULL DEFAULT false,
    ADD COLUMN distributor boolean NOT NULL DEFAULT false,
    -- Which medicines stop at the counter until the prescription is entered.
    ADD COLUMN rx_ask text NOT NULL DEFAULT 'all' CHECK (rx_ask IN ('all', 'H1'));
GRANT UPDATE (medical, distributor, rx_ask) ON businesses TO retailerswish_app;

-- Licences belong to the premises.
ALTER TABLE stores
    ADD COLUMN drug_licence text NOT NULL DEFAULT '',
    ADD COLUMN pharmacist text NOT NULL DEFAULT '',
    ADD COLUMN fssai text NOT NULL DEFAULT '';
GRANT INSERT (drug_licence, pharmacist, fssai), UPDATE (drug_licence, pharmacist, fssai)
    ON stores TO retailerswish_app;

ALTER TABLE items
    ADD COLUMN salt text NOT NULL DEFAULT '',
    ADD COLUMN schedule text NOT NULL DEFAULT '' CHECK (schedule IN ('', 'H', 'H1', 'X')),
    ADD COLUMN pack integer NOT NULL DEFAULT 1 CHECK (pack BETWEEN 1 AND 100), -- tablets in a strip
    ADD COLUMN rack text NOT NULL DEFAULT '',
    ADD COLUMN case_size integer NOT NULL DEFAULT 0 CHECK (case_size >= 0),    -- units in a case
    ADD COLUMN scheme_buy integer NOT NULL DEFAULT 0 CHECK (scheme_buy >= 0),  -- 10 + 1 free
    ADD COLUMN scheme_free integer NOT NULL DEFAULT 0 CHECK (scheme_free >= 0);
GRANT UPDATE (salt, schedule, pack, rack, case_size, scheme_buy, scheme_free)
    ON items TO retailerswish_app;

ALTER TABLE document_lines
    ADD COLUMN free bigint NOT NULL DEFAULT 0 CHECK (free >= 0),  -- extra pieces without a price
    ADD COLUMN schedule text NOT NULL DEFAULT '';                 -- as it was on that day
ALTER TABLE sale_order_lines ADD COLUMN free bigint NOT NULL DEFAULT 0 CHECK (free >= 0);
ALTER TABLE documents ADD COLUMN due date;  -- when the rest must be paid
ALTER TABLE stock_moves ADD COLUMN line integer;  -- of the document

CREATE TABLE price_lists (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    base        text NOT NULL CHECK (base IN ('price', 'wholesale')),
    less_bp     integer NOT NULL DEFAULT 0 CHECK (less_bp BETWEEN 0 AND 10000),
    active      boolean NOT NULL DEFAULT true,
    UNIQUE (business_id, id)
);
CREATE UNIQUE INDEX ON price_lists (business_id, lower(name));
-- Items with their own price on a list.
CREATE TABLE price_list_items (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    list_id     uuid NOT NULL,
    item_id     uuid NOT NULL,
    price       bigint NOT NULL CHECK (price >= 0),
    UNIQUE (business_id, list_id, item_id),
    FOREIGN KEY (business_id, list_id) REFERENCES price_lists (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
GRANT SELECT, INSERT, UPDATE (name, base, less_bp, active) ON price_lists TO retailerswish_app;
GRANT SELECT, INSERT, UPDATE (price), DELETE ON price_list_items TO retailerswish_app;

-- A salesperson who signs in sees only their own beats.
ALTER TABLE salespeople
    ADD COLUMN user_id uuid,
    ADD FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id);
CREATE UNIQUE INDEX ON salespeople (business_id, user_id);
GRANT UPDATE (user_id) ON salespeople TO retailerswish_app;

-- A round of customers that a salesperson visits on fixed days.
CREATE TABLE beats (
    id             uuid PRIMARY KEY,
    business_id    uuid NOT NULL REFERENCES businesses (id),
    name           text NOT NULL,
    days           integer[] NOT NULL DEFAULT '{}' CHECK (days <@ '{1,2,3,4,5,6,7}'), -- Monday is 1
    salesperson_id uuid,
    active         boolean NOT NULL DEFAULT true,
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, salesperson_id) REFERENCES salespeople (business_id, id)
);
CREATE UNIQUE INDEX ON beats (business_id, lower(name));
GRANT SELECT, INSERT, UPDATE (name, days, salesperson_id, active) ON beats TO retailerswish_app;

ALTER TABLE parties
    ADD COLUMN drug_licence text NOT NULL DEFAULT '',
    ADD COLUMN credit_days integer CHECK (credit_days BETWEEN 0 AND 3650), -- null means no due date
    ADD COLUMN beat_id uuid,
    ADD COLUMN price_list_id uuid,
    ADD FOREIGN KEY (business_id, beat_id) REFERENCES beats (business_id, id),
    ADD FOREIGN KEY (business_id, price_list_id) REFERENCES price_lists (business_id, id);
GRANT UPDATE (drug_licence, credit_days, beat_id, price_list_id) ON parties TO retailerswish_app;

CREATE TABLE prescriptions (
    document_id     uuid PRIMARY KEY,
    business_id     uuid NOT NULL,
    patient         text NOT NULL CHECK (patient <> ''),
    patient_address text NOT NULL DEFAULT '',
    phone           text NOT NULL DEFAULT '',
    doctor          text NOT NULL CHECK (doctor <> ''),
    doctor_reg      text NOT NULL DEFAULT '',
    doctor_address  text NOT NULL DEFAULT '',
    day             date,
    refill_on       date,
    UNIQUE (business_id, document_id),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id)
);
CREATE INDEX ON prescriptions (business_id, refill_on) WHERE refill_on IS NOT NULL;
CREATE TABLE refill_calls (
    document_id uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, document_id) REFERENCES prescriptions (business_id, document_id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);

CREATE TABLE field_visits (
    id             uuid PRIMARY KEY,
    business_id    uuid NOT NULL,
    party_id       uuid NOT NULL,
    salesperson_id uuid,
    result         text NOT NULL CHECK (result IN ('order', 'no_order', 'closed')),
    order_id       uuid,
    note           text NOT NULL DEFAULT '',
    user_id        uuid NOT NULL,
    at             timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, salesperson_id) REFERENCES salespeople (business_id, id),
    FOREIGN KEY (business_id, order_id) REFERENCES sale_orders (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON field_visits (business_id, at);

-- Money a salesperson collected. It reaches the customer's account and the shop's cash
-- only when the office has it in hand.
CREATE TABLE field_collections (
    id             uuid PRIMARY KEY,
    business_id    uuid NOT NULL,
    party_id       uuid NOT NULL,
    salesperson_id uuid,
    method         text NOT NULL CHECK (method IN ('cash', 'upi', 'cheque')),
    amount         bigint NOT NULL CHECK (amount > 0),
    reference      text NOT NULL DEFAULT '',
    cheque_date    date,
    note           text NOT NULL DEFAULT '',
    user_id        uuid NOT NULL,
    at             timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, salesperson_id) REFERENCES salespeople (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON field_collections (business_id, at);
CREATE TABLE field_collection_ends (
    collection_id uuid PRIMARY KEY,
    business_id   uuid NOT NULL,
    kind          text NOT NULL CHECK (kind IN ('received', 'declined')),
    note          text NOT NULL DEFAULT '',
    user_id       uuid NOT NULL,
    at            timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, collection_id) REFERENCES field_collections (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);

-- Bills that leave together in one vehicle. What became of each is in delivery_events.
CREATE TABLE trips (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    number      text NOT NULL,
    vehicle     text NOT NULL DEFAULT '',
    driver      text NOT NULL,
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    UNIQUE (business_id, number),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON trips (business_id, at);
CREATE TABLE trip_bills (
    trip_id     uuid NOT NULL,
    business_id uuid NOT NULL,
    document_id uuid NOT NULL,
    PRIMARY KEY (trip_id, document_id),
    FOREIGN KEY (business_id, trip_id) REFERENCES trips (business_id, id),
    FOREIGN KEY (business_id, document_id) REFERENCES deliveries (business_id, document_id)
);
CREATE INDEX ON trip_bills (business_id, document_id);
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in [*EDITED, *LEDGERS]:
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
    for table in EDITED:
        run(
            f"CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION log_change()"
        )
    for table in LEDGERS:
        run(f"GRANT SELECT, INSERT ON {table} TO retailerswish_app")
        run(
            f"CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()"
        )
    run(
        "CREATE POLICY own_store ON trips AS RESTRICTIVE "
        "USING (current_store() IS NULL OR store_id = current_store())"
    )
