"""Points that depend on the member level, journal entries that repeat, costs that several stores
share, and attendance from the shop's fingerprint device."""

from alembic import op

revision = "small_extras"
down_revision = "clean_start"

SCHEMA = r"""
ALTER TABLE member_levels ADD COLUMN points_percent integer NOT NULL DEFAULT 100 CHECK (points_percent BETWEEN 0 AND 1000);
GRANT INSERT (points_percent), UPDATE (points_percent) ON member_levels TO retailerswish_app;

-- What each store bears of an expense. Who paid it does not change.
CREATE TABLE expense_shares (
    entry_id    uuid NOT NULL REFERENCES money_entries (id),
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    amount      bigint NOT NULL CHECK (amount > 0),
    PRIMARY KEY (entry_id, store_id),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id)
);
GRANT SELECT, INSERT ON expense_shares TO retailerswish_app;
ALTER TABLE repeating_expenses ADD COLUMN shares jsonb NOT NULL DEFAULT '[]';  -- [{store_id, amount}]

CREATE TABLE repeating_journals (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    store_id    uuid,                        -- whose drawer, when money moves
    note        text NOT NULL DEFAULT '',
    lines       jsonb NOT NULL,              -- [{account, amount}]
    day         smallint NOT NULL CHECK (day BETWEEN 1 AND 31),
    next_on     date NOT NULL,
    active      boolean NOT NULL DEFAULT true,
    problem     text NOT NULL DEFAULT '',    -- why it stopped by itself
    user_id     uuid NOT NULL,
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON repeating_journals (business_id) WHERE active;
GRANT SELECT, INSERT, UPDATE (next_on, active, problem) ON repeating_journals TO retailerswish_app;

ALTER TABLE employees ADD COLUMN device_number text NOT NULL DEFAULT '';  -- on the fingerprint device
CREATE UNIQUE INDEX employees_device_number ON employees (business_id, device_number) WHERE device_number <> '';
GRANT INSERT (device_number), UPDATE (device_number) ON employees TO retailerswish_app;
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in ("expense_shares", "repeating_journals"):
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
    run("CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON expense_shares "
        "FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()")
    # The date moves on by itself every month, which nobody has to see in the history.
    run("CREATE TRIGGER log_change AFTER INSERT OR UPDATE OF active OR DELETE ON repeating_journals "
        "FOR EACH ROW EXECUTE FUNCTION log_change()")
