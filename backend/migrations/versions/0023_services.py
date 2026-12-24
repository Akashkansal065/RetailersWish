"""Repairs, alterations, daily deliveries, claims, licences, targets, places of visits, and crates."""

from alembic import op

revision = "services"
down_revision = "members"

SCHEMA = r"""
-- ---- Repairs and alterations ----
CREATE TABLE work_orders (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('repair', 'alteration')),
    number      text NOT NULL,
    party_id    uuid,
    party_name  text NOT NULL,
    phone       text NOT NULL DEFAULT '',
    thing       text NOT NULL,                 -- what the customer left, such as "Samsung TV 43 inch"
    serial      text NOT NULL DEFAULT '',
    wanted      text NOT NULL DEFAULT '',      -- the fault, or what to change
    measures    jsonb NOT NULL DEFAULT '[]',   -- [["Waist", "34"], ...]
    promised    date,
    estimate    bigint CHECK (estimate >= 0),
    lines       jsonb NOT NULL DEFAULT '[]',   -- parts and work for the bill: [{item_id, qty, price}]
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    UNIQUE (business_id, number),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON work_orders (business_id, at);
ALTER TABLE work_orders ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON work_orders USING (business_id = current_business());
CREATE POLICY own_store ON work_orders AS RESTRICTIVE USING (current_store() IS NULL OR store_id = current_store());
GRANT SELECT, INSERT, UPDATE (party_id, party_name, phone, thing, serial, wanted, measures, promised, estimate, lines)
    ON work_orders TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON work_orders FOR EACH ROW EXECUTE FUNCTION log_change();
-- The newest one is the state.
CREATE TABLE work_steps (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    order_id    uuid NOT NULL,
    state       text NOT NULL CHECK (state IN ('received', 'working', 'waiting', 'ready', 'given_back', 'cancelled')),
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, order_id) REFERENCES work_orders (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON work_steps (business_id, order_id, seq);

-- ---- Goods that a customer gets every day, such as milk ----
CREATE TABLE standing_orders (
    id           uuid PRIMARY KEY,
    business_id  uuid NOT NULL,
    party_id     uuid NOT NULL,
    item_id      uuid NOT NULL,
    qty          bigint NOT NULL CHECK (qty > 0),
    days         integer[] NOT NULL CHECK (days <@ '{1,2,3,4,5,6,7}' AND days <> '{}'),  -- Monday is 1
    starts       date NOT NULL,
    ends         date,
    paused_from  date,
    paused_until date,
    user_id      uuid NOT NULL,
    CHECK ((paused_from IS NULL) = (paused_until IS NULL) AND paused_until >= paused_from),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON standing_orders (business_id, party_id);
ALTER TABLE standing_orders ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON standing_orders USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (ends, paused_from, paused_until) ON standing_orders TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON standing_orders FOR EACH ROW EXECUTE FUNCTION log_change();
-- Days that went differently. The newest mark of a day counts. Every other day went as agreed.
CREATE TABLE standing_marks (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    order_id    uuid NOT NULL,
    day         date NOT NULL,
    qty         bigint NOT NULL CHECK (qty >= 0),
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, order_id) REFERENCES standing_orders (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON standing_marks (business_id, order_id, day, seq);
-- Up to which day a customer's deliveries are on a bill. The newest one counts.
CREATE TABLE standing_bills (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    party_id    uuid NOT NULL,
    until       date,  -- empty when the first bill was undone
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON standing_bills (business_id, party_id, seq);

-- ---- Goods sent back that the supplier still has to accept ----
CREATE TABLE claim_steps (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    document_id uuid NOT NULL,  -- a purchase return
    state       text NOT NULL CHECK (state IN ('waiting', 'accepted', 'refused')),
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON claim_steps (business_id, document_id, seq);

-- ---- Licences that end ----
ALTER TABLE stores ADD COLUMN drug_licence_until date, ADD COLUMN fssai_until date;
GRANT INSERT (drug_licence_until, fssai_until), UPDATE (drug_licence_until, fssai_until) ON stores TO retailerswish_app;
ALTER TABLE parties ADD COLUMN licence_until date;
GRANT UPDATE (licence_until) ON parties TO retailerswish_app;

-- ---- What a salesperson should sell in a month, before GST ----
CREATE TABLE sales_targets (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id    uuid NOT NULL,
    salesperson_id uuid NOT NULL,
    month          date NOT NULL CHECK (extract(day FROM month) = 1),
    amount         bigint NOT NULL CHECK (amount >= 0),
    UNIQUE (business_id, salesperson_id, month),
    FOREIGN KEY (business_id, salesperson_id) REFERENCES salespeople (business_id, id)
);
ALTER TABLE sales_targets ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON sales_targets USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (amount) ON sales_targets TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON sales_targets FOR EACH ROW EXECUTE FUNCTION log_change();

-- ---- Where a visit was noted. Only when the shop turned it on. ----
ALTER TABLE businesses ADD COLUMN visit_places boolean NOT NULL DEFAULT false;
GRANT UPDATE (visit_places) ON businesses TO retailerswish_app;
ALTER TABLE field_visits
    ADD COLUMN lat double precision CHECK (lat BETWEEN -90 AND 90),
    ADD COLUMN lng double precision CHECK (lng BETWEEN -180 AND 180),
    ADD COLUMN within integer CHECK (within >= 0);  -- metres

-- ---- Crates, bottles and cylinders that come back ----
CREATE TABLE crate_kinds (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    active      boolean NOT NULL DEFAULT true,
    UNIQUE (business_id, id)
);
CREATE UNIQUE INDEX ON crate_kinds (business_id, lower(name));
ALTER TABLE crate_kinds ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON crate_kinds USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (name, active) ON crate_kinds TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON crate_kinds FOR EACH ROW EXECUTE FUNCTION log_change();
CREATE TABLE crate_moves (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    party_id    uuid NOT NULL,
    kind_id     uuid NOT NULL,
    count       integer NOT NULL CHECK (count <> 0),  -- positive went to the customer
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, kind_id) REFERENCES crate_kinds (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON crate_moves (business_id, party_id, kind_id);
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in ("work_steps", "standing_marks", "standing_bills", "claim_steps", "crate_moves"):
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
        run(f"GRANT SELECT, INSERT ON {table} TO retailerswish_app")
        run(
            f"CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()"
        )
