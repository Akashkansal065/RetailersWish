"""Dues let go, usual credit, slabs, typed prices, stopped batches, shelf life, undoing what was made,
shop holidays, and extras on salaries. What a comparison with ERPNext showed to be missing."""

from alembic import op

revision = "compared"
down_revision = "kits"

SCHEMA = r"""
-- ---- Dues that the shop gives up ----
ALTER TABLE party_entries
    DROP CONSTRAINT party_entries_kind_check,
    ADD CONSTRAINT party_entries_kind_check CHECK (kind IN ('opening', 'document', 'payment', 'reversal', 'deposit', 'let_go'));
ALTER TABLE businesses
    ADD COLUMN let_go_limit bigint NOT NULL DEFAULT 0 CHECK (let_go_limit >= 0),        -- without special permission
    ADD COLUMN usual_credit bigint CHECK (usual_credit >= 0),                            -- for customers without a limit of their own
    ADD COLUMN overdue_ignore bigint NOT NULL DEFAULT 0 CHECK (overdue_ignore >= 0),     -- a few rupees do not stop credit
    ADD COLUMN stock_check text NOT NULL DEFAULT 'warn' CHECK (stock_check IN ('off', 'warn', 'stop'));
GRANT UPDATE (let_go_limit, usual_credit, overdue_ignore, stock_check) ON businesses TO retailerswish_app;
ALTER TABLE roles ADD COLUMN discount_limit integer CHECK (discount_limit BETWEEN 0 AND 100);  -- or null for the shop's
GRANT INSERT (discount_limit), UPDATE (discount_limit) ON roles TO retailerswish_app;

-- ---- Offers from a quantity on, prices typed at the counter ----
ALTER TABLE offers ADD COLUMN least bigint NOT NULL DEFAULT 0 CHECK (least >= 0);  -- of all items it covers together
ALTER TABLE items
    ADD COLUMN ask_price boolean NOT NULL DEFAULT false,
    ADD COLUMN shelf_days integer CHECK (shelf_days BETWEEN 1 AND 3650);  -- of what the shop makes or packs
GRANT UPDATE (ask_price, shelf_days) ON items TO retailerswish_app;

-- ---- A batch that must not be sold, such as one that the maker calls back ----
ALTER TABLE batches ADD COLUMN stopped boolean NOT NULL DEFAULT false;
GRANT UPDATE (stopped) ON batches TO retailerswish_app;

-- ---- Undoing what was made or packed ----
ALTER TABLE stock_moves ADD COLUMN work_id uuid;  -- the production or the repacking
CREATE INDEX ON stock_moves (business_id, work_id) WHERE work_id IS NOT NULL;
CREATE TABLE work_undone (
    work_id     uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
GRANT SELECT, INSERT ON work_undone TO retailerswish_app;
CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON work_undone
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change();

-- ---- Days on which the shop is closed, and staff are paid ----
CREATE TABLE holidays (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    store_id    uuid,  -- or null for every store
    day         date NOT NULL,
    name        text NOT NULL,
    UNIQUE NULLS NOT DISTINCT (business_id, store_id, day),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id)
);
GRANT SELECT, INSERT, DELETE ON holidays TO retailerswish_app;
-- ---- A bonus or a deduction, written down when it happens ----
CREATE TABLE staff_extras (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    employee_id uuid NOT NULL,
    day         date NOT NULL,
    amount      bigint NOT NULL CHECK (amount <> 0),  -- less than nothing is taken off
    note        text NOT NULL,
    user_id     uuid NOT NULL,
    FOREIGN KEY (business_id, employee_id) REFERENCES employees (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON staff_extras (business_id, employee_id, day);
GRANT SELECT, INSERT, DELETE ON staff_extras TO retailerswish_app;
"""

POSTINGS = """
UNION ALL
SELECT e.business_id, CASE WHEN e.reverses IS NOT NULL THEN e.reverses || ':x' ELSE e.id::text END, 'let_go', e.at,
       x.account, CASE p.kind WHEN 'customer' THEN 1 ELSE -1 END * x.sign * e.amount, NULL::uuid, e.id, '', p.name
FROM party_entries e JOIN parties p ON p.id = e.party_id LEFT JOIN party_entries o ON o.id = e.reverses
CROSS JOIN LATERAL (VALUES ('clearing', 1), ('let_go', -1)) x (account, sign)
WHERE coalesce(o.kind, e.kind) = 'let_go'
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in ("work_undone", "holidays", "staff_extras"):
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
    run("CREATE POLICY own_store ON staff_extras AS RESTRICTIVE USING (current_store() IS NULL "
        "OR EXISTS (SELECT FROM employees o WHERE o.id = employee_id))")
    for table in ("holidays", "staff_extras"):
        run(f"CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION log_change()")
    now = run("SELECT pg_get_viewdef('postings'::regclass)").fetchone()[0].rstrip().rstrip(";")
    run(f"CREATE OR REPLACE VIEW postings WITH (security_invoker = true) AS {now} {POSTINGS}")
