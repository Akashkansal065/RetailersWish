"""Leave that is counted, late marks, work on days off, leave requests, coming and going, what someone
gets when they leave, money that staff spend for the shop, papers that end, and terms for more documents."""

from alembic import op

revision = "staff_more"
down_revision = "compared"

SCHEMA = r"""
ALTER TABLE employees
    ADD COLUMN leave_carry smallint NOT NULL DEFAULT 0 CHECK (leave_carry BETWEEN 0 AND 366),  -- unused days that go into the next year, at most
    ADD COLUMN leave_from smallint NOT NULL DEFAULT extract(year FROM now() AT TIME ZONE 'Asia/Kolkata'),  -- leave is counted from this year on
    ADD COLUMN leave_brought smallint NOT NULL DEFAULT 0 CHECK (leave_brought BETWEEN 0 AND 366),  -- days left from before that year
    ADD COLUMN off_work text NOT NULL DEFAULT 'nothing' CHECK (off_work IN ('nothing', 'pay', 'leave'));  -- for work on a day off
GRANT UPDATE (leave_carry, leave_brought, off_work) ON employees TO retailerswish_app;
ALTER TABLE attendance
    DROP CONSTRAINT attendance_status_check,
    ADD CONSTRAINT attendance_status_check CHECK (status IN ('present', 'half', 'half_leave', 'absent', 'leave', 'off')),
    ADD COLUMN late smallint NOT NULL DEFAULT 0 CHECK (late BETWEEN 0 AND 1440);  -- minutes
ALTER TABLE businesses
    ADD COLUMN late_marks smallint CHECK (late_marks BETWEEN 1 AND 31),  -- so many in a month cost half a day, or null for never
    ADD COLUMN quote_terms text NOT NULL DEFAULT '',
    ADD COLUMN order_terms text NOT NULL DEFAULT '';
GRANT UPDATE (late_marks, quote_terms, order_terms) ON businesses TO retailerswish_app;
ALTER TABLE pay_terms ADD COLUMN ptax_feb bigint CHECK (ptax_feb >= 0);  -- or null when February is like the others
ALTER TABLE payslips
    ADD COLUMN extra_halves integer NOT NULL DEFAULT 0,  -- paid on top for work on days off
    ADD COLUMN late integer NOT NULL DEFAULT 0,          -- how often
    ADD COLUMN late_halves integer NOT NULL DEFAULT 0;   -- taken off for it
ALTER TABLE staff_extras ADD COLUMN kind text NOT NULL DEFAULT 'extra'
    CHECK (kind IN ('extra', 'arrears', 'leaving'));  -- no PF or ESI on what someone gets for leaving
GRANT INSERT (kind) ON staff_extras TO retailerswish_app;
ALTER TABLE staff_entries
    DROP CONSTRAINT staff_entries_check,
    ADD CONSTRAINT staff_entries_check CHECK ((account = 'advance' AND kind IN ('opening', 'given', 'repaid', 'recovered'))
        OR (account = 'salary' AND kind IN ('earned', 'paid', 'recovered', 'spent')));  -- spent: from their own pocket, for the shop

CREATE TABLE leave_requests (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    employee_id uuid NOT NULL,
    first       date NOT NULL,
    last        date NOT NULL CHECK (last BETWEEN first AND first + 60),
    half        boolean NOT NULL DEFAULT false,
    reason      text NOT NULL DEFAULT '',
    at          timestamptz NOT NULL DEFAULT now(),
    approved    boolean,
    answered_by uuid,
    answered_at timestamptz,
    FOREIGN KEY (business_id, employee_id) REFERENCES employees (business_id, id),
    FOREIGN KEY (business_id, answered_by) REFERENCES users (business_id, id)
);
CREATE INDEX ON leave_requests (business_id, employee_id);
GRANT SELECT, INSERT, UPDATE (approved, answered_by, answered_at), DELETE ON leave_requests TO retailerswish_app;

-- What an employee presses on their own phone. The marks of the manager decide.
CREATE TABLE clockings (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    employee_id uuid NOT NULL,
    going       boolean NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, employee_id) REFERENCES employees (business_id, id)
);
CREATE INDEX ON clockings (business_id, employee_id, at);
GRANT SELECT, INSERT ON clockings TO retailerswish_app;

-- Papers that end, such as a driving licence, and things of the shop that they have.
CREATE TABLE staff_things (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    employee_id uuid NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('paper', 'thing')),
    name        text NOT NULL,
    number      text NOT NULL DEFAULT '',
    until       date,
    back_on     date,
    FOREIGN KEY (business_id, employee_id) REFERENCES employees (business_id, id)
);
CREATE INDEX ON staff_things (business_id, employee_id);
GRANT SELECT, INSERT, UPDATE (back_on), DELETE ON staff_things TO retailerswish_app;
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in ("leave_requests", "clockings", "staff_things"):
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
        run(f"CREATE POLICY own_store ON {table} AS RESTRICTIVE USING (current_store() IS NULL "
            "OR EXISTS (SELECT FROM employees o WHERE o.id = employee_id))")
    for table in ("leave_requests", "staff_things"):
        run(f"CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION log_change()")
    run("CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON clockings "
        "FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()")
