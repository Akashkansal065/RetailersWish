"""Income tax on salaries, the numbers for PF, ESI and tax returns, and questions to an assistant."""

from alembic import op

revision = "assistant"
down_revision = "connections"

SCHEMA = r"""
ALTER TABLE employees
    ADD COLUMN uan text NOT NULL DEFAULT '' CHECK (uan ~ '^([0-9]{12})?$'),
    ADD COLUMN esi_number text NOT NULL DEFAULT '' CHECK (esi_number ~ '^([0-9]{10})?$'),
    ADD COLUMN pan text NOT NULL DEFAULT '' CHECK (pan ~ '^([A-Z]{5}[0-9]{4}[A-Z])?$');
GRANT UPDATE (uan, esi_number, pan) ON employees TO retailerswish_app;
ALTER TABLE pay_terms ADD COLUMN tds bigint NOT NULL DEFAULT 0 CHECK (tds >= 0);  -- income tax for a month
ALTER TABLE payslips
    ADD COLUMN tds bigint NOT NULL DEFAULT 0 CHECK (tds >= 0),
    ADD COLUMN wages bigint,  -- on which PF and ESI were worked out. Empty for older payslips.
    DROP CONSTRAINT payslips_check1,
    ADD CONSTRAINT payslips_net CHECK (net = gross - pf - esi - ptax - tds - recovered);

-- Questions and bill photos go to Anthropic, so the owner has to turn it on.
ALTER TABLE businesses ADD COLUMN assistant boolean NOT NULL DEFAULT false;
GRANT UPDATE (assistant) ON businesses TO retailerswish_app;
CREATE TABLE assistant_uses (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('question', 'bill')),
    tokens_in   integer NOT NULL DEFAULT 0,
    tokens_out  integer NOT NULL DEFAULT 0,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON assistant_uses (business_id, at);
ALTER TABLE assistant_uses ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON assistant_uses USING (business_id = current_business());
GRANT SELECT, INSERT ON assistant_uses TO retailerswish_app;
CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON assistant_uses
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change();
"""

POSTINGS = """
UNION ALL
SELECT p.business_id, p.id || s.suffix, 'payslip', p.at, 'tds_due', -s.sign * p.tds, NULL::uuid, p.id,
       p.number, 'Salary for ' || to_char(p.month, 'FMMonth YYYY')
FROM payslips p
JOIN (VALUES ('', 1), (':x', -1)) s (suffix, sign)
    ON s.sign = 1 OR EXISTS (SELECT FROM payslip_cancels c WHERE c.payslip_id = p.id)
WHERE p.tds <> 0
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    now = run("SELECT pg_get_viewdef('postings'::regclass)").fetchone()[0].rstrip().rstrip(";")
    run(f"CREATE OR REPLACE VIEW postings WITH (security_invoker = true) AS {now} {POSTINGS}")
