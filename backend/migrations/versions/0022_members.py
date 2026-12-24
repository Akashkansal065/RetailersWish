"""Members with their own offers, birthdays, keeping in touch, and dues paid in instalments."""

from alembic import op

revision = "members"
down_revision = "scales"

SCHEMA = r"""
-- Such as Silver and Gold. What members get are offers that only their level has.
CREATE TABLE member_levels (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    months      integer NOT NULL DEFAULT 12 CHECK (months BETWEEN 0 AND 120),  -- 0 never ends
    item_id     uuid,  -- buying this service makes a customer a member
    active      boolean NOT NULL DEFAULT true,
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
CREATE UNIQUE INDEX ON member_levels (business_id, lower(name));
ALTER TABLE member_levels ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON member_levels USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (name, months, item_id, active) ON member_levels TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON member_levels
    FOR EACH ROW EXECUTE FUNCTION log_change();
ALTER TABLE offers ADD COLUMN level_id uuid,
    ADD FOREIGN KEY (business_id, level_id) REFERENCES member_levels (business_id, id);
ALTER TABLE parties
    ADD COLUMN birthday text NOT NULL DEFAULT '' CHECK (birthday ~ '^((0[1-9]|1[0-2])-[0-3][0-9])?$'),  -- without the year
    ADD COLUMN level_id uuid,
    ADD COLUMN member_until date,
    ADD FOREIGN KEY (business_id, level_id) REFERENCES member_levels (business_id, id);
GRANT UPDATE (birthday, level_id, member_until) ON parties TO retailerswish_app;

-- So that nobody gets the same greeting twice.
CREATE TABLE customer_contacts (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    party_id    uuid NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('birthday', 'away')),
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON customer_contacts (business_id, party_id, at);

-- When a customer promised to pay what they owe already. The dues stay in party_entries.
CREATE TABLE instalment_plans (
    id           uuid PRIMARY KEY,
    business_id  uuid NOT NULL,
    party_id     uuid NOT NULL,
    number       text NOT NULL,
    total        bigint NOT NULL CHECK (total > 0),
    note         text NOT NULL DEFAULT '',
    user_id      uuid NOT NULL,
    at           timestamptz NOT NULL DEFAULT now(),
    ended_at     timestamptz,  -- given up before it was paid
    request_hash bytea NOT NULL,
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON instalment_plans (business_id, party_id);
CREATE TABLE instalments (
    business_id uuid NOT NULL,
    plan_id     uuid NOT NULL,
    due         date NOT NULL,
    amount      bigint NOT NULL CHECK (amount > 0),
    PRIMARY KEY (plan_id, due),
    FOREIGN KEY (business_id, plan_id) REFERENCES instalment_plans (business_id, id)
);
CREATE TABLE instalment_payments (
    business_id uuid NOT NULL,
    plan_id     uuid NOT NULL,
    entry_id    uuid PRIMARY KEY,
    FOREIGN KEY (business_id, plan_id) REFERENCES instalment_plans (business_id, id),
    FOREIGN KEY (business_id, entry_id) REFERENCES party_entries (business_id, id)
);
CREATE INDEX ON instalment_payments (business_id, plan_id);
ALTER TABLE instalment_plans ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON instalment_plans USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (ended_at) ON instalment_plans TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON instalment_plans
    FOR EACH ROW EXECUTE FUNCTION log_change();

-- For plans that still run: what was paid, what should have been, and what comes later.
CREATE VIEW running_instalments WITH (security_invoker = true) AS
SELECT p.id, p.party_id, p.total, x.paid, d.by_now, d.later, d.next_due,
       greatest(d.by_now - x.paid, 0) AS overdue
FROM instalment_plans p
CROSS JOIN LATERAL (SELECT coalesce(-sum(e.amount), 0)::bigint AS paid FROM instalment_payments q
    JOIN party_entries e ON e.id = q.entry_id
    WHERE q.plan_id = p.id AND NOT EXISTS (SELECT FROM party_entries r WHERE r.reverses = e.id)) x
CROSS JOIN LATERAL (SELECT
    coalesce(sum(i.amount) FILTER (WHERE i.due < (now() AT TIME ZONE 'Asia/Kolkata')::date), 0)::bigint AS by_now,
    coalesce(sum(i.amount) FILTER (WHERE i.due >= (now() AT TIME ZONE 'Asia/Kolkata')::date), 0)::bigint AS later,
    (SELECT min(s.due) FROM (SELECT o.due, sum(o.amount) OVER (ORDER BY o.due) AS up_to
        FROM instalments o WHERE o.plan_id = p.id) s WHERE s.up_to > x.paid) AS next_due
    FROM instalments i WHERE i.plan_id = p.id) d
WHERE p.ended_at IS NULL AND x.paid < p.total;
GRANT SELECT ON running_instalments TO retailerswish_app;
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in ("customer_contacts", "instalments", "instalment_payments"):
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
        run(f"GRANT SELECT, INSERT ON {table} TO retailerswish_app")
        run(
            f"CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()"
        )
