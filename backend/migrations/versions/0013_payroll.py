"""Staff on the payroll: attendance, advances, payslips and salary payments."""

from alembic import op

revision = "0013"
down_revision = "subscriptions"

LEDGERS = ["pay_terms", "attendance", "payslips", "payslip_cancels", "staff_entries"]

SCHEMA = r"""
-- Someone the shop pays. They may also have a login, or sell on commission.
CREATE TABLE employees (
    id             uuid PRIMARY KEY,
    business_id    uuid NOT NULL REFERENCES businesses (id),
    store_id       uuid NOT NULL,
    name           text NOT NULL,
    phone          text NOT NULL DEFAULT '',
    title          text NOT NULL DEFAULT '',
    joined         date NOT NULL,
    left_on        date,                     -- the last day of work
    weekly_off     smallint CHECK (weekly_off BETWEEN 0 AND 6),  -- 0 is Monday
    leave_days     smallint NOT NULL DEFAULT 0 CHECK (leave_days BETWEEN 0 AND 366),  -- paid, in a year
    advance_cut    bigint CHECK (advance_cut >= 0),  -- taken back from each salary, or null for all
    user_id        uuid,
    salesperson_id uuid,
    CHECK (left_on >= joined),
    UNIQUE (business_id, id),
    UNIQUE (business_id, user_id),
    UNIQUE (business_id, salesperson_id),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id),
    FOREIGN KEY (business_id, salesperson_id) REFERENCES salespeople (business_id, id)
);
ALTER TABLE employees ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON employees USING (business_id = current_business());
CREATE POLICY own_store ON employees AS RESTRICTIVE
    USING (current_store() IS NULL OR store_id = current_store());
GRANT SELECT, INSERT, UPDATE (store_id, name, phone, title, joined, left_on, weekly_off, leave_days,
    advance_cut, user_id, salesperson_id) ON employees TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON employees
    FOR EACH ROW EXECUTE FUNCTION log_change();

-- What someone earns from a day on. A later row for the same day replaces an earlier one.
CREATE TABLE pay_terms (
    seq           bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    id            uuid PRIMARY KEY,
    business_id   uuid NOT NULL,
    employee_id   uuid NOT NULL,
    starts        date NOT NULL,
    pay_type      text NOT NULL CHECK (pay_type IN ('monthly', 'daily')),
    amount        bigint NOT NULL CHECK (amount > 0),        -- for a month or a day
    basic         bigint CHECK (basic BETWEEN 0 AND amount), -- the part that is basic pay, or null for all
    overtime_rate bigint NOT NULL DEFAULT 0 CHECK (overtime_rate >= 0),  -- for an hour
    pf            boolean NOT NULL DEFAULT false,
    esi           boolean NOT NULL DEFAULT false,
    ptax          bigint NOT NULL DEFAULT 0 CHECK (ptax >= 0),  -- professional tax for a month
    pay_to        text NOT NULL DEFAULT '',                  -- a UPI ID or a bank account
    user_id       uuid NOT NULL,
    at            timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, employee_id) REFERENCES employees (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON pay_terms (business_id, employee_id, starts, seq);

-- The newest mark of a day counts. Without a status the day is unmarked again.
CREATE TABLE attendance (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    employee_id uuid NOT NULL,
    day         date NOT NULL,
    status      text CHECK (status IN ('present', 'half', 'absent', 'leave', 'off')),
    overtime    integer NOT NULL DEFAULT 0 CHECK (overtime BETWEEN 0 AND 1440),  -- minutes
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, employee_id) REFERENCES employees (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON attendance (business_id, employee_id, day, seq);

CREATE TABLE payslips (
    id               uuid PRIMARY KEY,
    business_id      uuid NOT NULL,
    employee_id      uuid NOT NULL,
    number           text NOT NULL,
    month            date NOT NULL CHECK (extract(day FROM month) = 1),
    at               timestamptz NOT NULL,   -- the date in the books: the end of the month
    pay_type         text NOT NULL,
    rate             bigint NOT NULL,
    days             jsonb NOT NULL,         -- how many days of each status
    half_days        integer NOT NULL,       -- paid days, times two
    overtime_minutes integer NOT NULL,
    salary           bigint NOT NULL,
    overtime         bigint NOT NULL,
    commission       bigint NOT NULL,
    bonus            bigint NOT NULL CHECK (bonus >= 0),
    deduction        bigint NOT NULL CHECK (deduction >= 0),
    gross            bigint NOT NULL,
    pf               bigint NOT NULL,
    esi              bigint NOT NULL,
    ptax             bigint NOT NULL,
    employer_pf      bigint NOT NULL,
    employer_esi     bigint NOT NULL,
    recovered        bigint NOT NULL CHECK (recovered >= 0),  -- of an advance
    net              bigint NOT NULL CHECK (net >= 0),
    note             text NOT NULL DEFAULT '',
    user_id          uuid NOT NULL,
    made_at          timestamptz NOT NULL DEFAULT now(),
    request_hash     bytea NOT NULL,
    CHECK (gross = salary + overtime + commission + bonus - deduction),
    CHECK (net = gross - pf - esi - ptax - recovered),
    UNIQUE (business_id, id),
    UNIQUE (business_id, number),
    FOREIGN KEY (business_id, employee_id) REFERENCES employees (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON payslips (business_id, month);
CREATE INDEX ON payslips (business_id, employee_id);
CREATE TABLE payslip_cancels (
    payslip_id  uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, payslip_id) REFERENCES payslips (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);

-- Two running balances for each person: the advance they owe the shop, and the salary
-- the shop owes them. A payment and its money entry have the same id.
CREATE TABLE staff_entries (
    seq         bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    employee_id uuid NOT NULL,
    account     text NOT NULL,
    kind        text NOT NULL,
    amount      bigint NOT NULL,
    payslip_id  uuid,
    reverses    uuid UNIQUE REFERENCES staff_entries (id),
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    CHECK ((account = 'advance' AND kind IN ('opening', 'given', 'repaid', 'recovered'))
        OR (account = 'salary' AND kind IN ('earned', 'paid', 'recovered'))),
    CHECK ((payslip_id IS NOT NULL) = (kind IN ('earned', 'recovered'))),
    FOREIGN KEY (business_id, employee_id) REFERENCES employees (business_id, id),
    FOREIGN KEY (business_id, payslip_id) REFERENCES payslips (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON staff_entries (business_id, employee_id, seq);

ALTER TABLE money_entries
    DROP CONSTRAINT money_entries_kind_check,
    ADD CONSTRAINT money_entries_kind_check CHECK (kind IN
        ('sale', 'refund', 'purchase', 'customer_payment', 'supplier_payment', 'expense',
         'voucher', 'journal', 'reversal', 'staff_advance', 'salary'));
"""

# Added to the end of the view "postings". See migration 0010 for how it works.
# Money that was handed over meets its staff entry in 'clearing'.
POSTINGS = r"""
UNION ALL
SELECT p.business_id, p.id || s.suffix, 'payslip', p.at, x.account, s.sign * x.amount, NULL::uuid, p.id,
       p.number, 'Salary for ' || to_char(p.month, 'FMMonth YYYY')
FROM payslips p
JOIN (VALUES ('', 1), (':x', -1)) s (suffix, sign)
    ON s.sign = 1 OR EXISTS (SELECT FROM payslip_cancels c WHERE c.payslip_id = p.id)
CROSS JOIN LATERAL (VALUES
    ('expense:Salaries', p.gross), ('staff_funds', p.employer_pf + p.employer_esi),
    ('pf_due', -p.pf - p.employer_pf), ('esi_due', -p.esi - p.employer_esi), ('ptax_due', -p.ptax),
    ('salaries_due', -p.net - p.recovered)
) x (account, amount) WHERE x.amount <> 0
UNION ALL
SELECT e.business_id,
       CASE e.kind WHEN 'recovered' THEN e.payslip_id || ':r' ELSE coalesce(e.reverses, e.id)::text END
           || CASE WHEN e.reverses IS NULL THEN '' ELSE ':x' END,
       CASE WHEN e.kind = 'opening' THEN 'opening' WHEN e.account = 'salary' THEN 'salary' ELSE 'staff_advance' END,
       e.at, x.account, x.amount, NULL::uuid, e.id, '',
       CASE WHEN e.kind = 'recovered' THEN 'Advance taken back from salary'
            WHEN e.account = 'salary' THEN 'Salary paid' ELSE 'Staff advance' END
FROM staff_entries e CROSS JOIN LATERAL (VALUES
    (CASE e.account WHEN 'advance' THEN 'staff_advances' ELSE 'salaries_due' END,
     CASE e.account WHEN 'advance' THEN e.amount ELSE -e.amount END),
    (CASE e.kind WHEN 'recovered' THEN NULL WHEN 'opening' THEN 'opening' ELSE 'clearing' END,
     CASE e.account WHEN 'advance' THEN -e.amount ELSE e.amount END)
) x (account, amount) WHERE e.kind <> 'earned' AND x.account IS NOT NULL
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
        # Someone limited to one store reaches only the staff of that store.
        owner, key = ("payslips", "payslip_id") if table == "payslip_cancels" else ("employees", "employee_id")
        run(
            f"CREATE POLICY own_store ON {table} AS RESTRICTIVE USING (current_store() IS NULL "
            f"OR EXISTS (SELECT FROM {owner} o WHERE o.id = {key}))"
        )
    # Whatever the view holds by now stays in it.
    now = run("SELECT pg_get_viewdef('postings'::regclass)").fetchone()[0].rstrip().rstrip(";")
    run(f"CREATE OR REPLACE VIEW postings WITH (security_invoker = true) AS {now} {POSTINGS}")
