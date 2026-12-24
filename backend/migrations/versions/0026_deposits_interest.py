"""Deposits for crates and bottles, and interest on instalments."""

from alembic import op

revision = "deposits"
down_revision = "assistant"

SCHEMA = r"""
ALTER TABLE crate_kinds ADD COLUMN deposit bigint NOT NULL DEFAULT 0 CHECK (deposit >= 0);  -- usual, for one
GRANT UPDATE (deposit) ON crate_kinds TO retailerswish_app;
ALTER TABLE crate_moves
    ADD COLUMN deposit bigint NOT NULL DEFAULT 0,  -- positive was taken from the customer
    ADD COLUMN method text NOT NULL DEFAULT ''
        CHECK (method IN ('', 'cash', 'upi', 'card', 'bank', 'dues', 'kept')),
    DROP CONSTRAINT crate_moves_count_check,
    ADD CONSTRAINT crate_moves_something CHECK (count <> 0 OR deposit <> 0),
    ADD CONSTRAINT crate_moves_method CHECK ((deposit = 0) = (method = '') AND (method <> 'kept' OR deposit < 0));
ALTER TABLE party_entries
    DROP CONSTRAINT party_entries_kind_check,
    ADD CONSTRAINT party_entries_kind_check CHECK (kind IN ('opening', 'document', 'payment', 'reversal', 'deposit'));
ALTER TABLE money_entries
    DROP CONSTRAINT money_entries_kind_check,
    ADD CONSTRAINT money_entries_kind_check CHECK (kind IN
        ('sale', 'refund', 'purchase', 'customer_payment', 'supplier_payment', 'expense',
         'voucher', 'journal', 'reversal', 'staff_advance', 'salary', 'crate_deposit'));

-- The interest is a debit note to the bill, and is part of the total.
ALTER TABLE instalment_plans
    ADD COLUMN rate_bp integer NOT NULL DEFAULT 0 CHECK (rate_bp BETWEEN 0 AND 6000),  -- for a year, on the first amount
    ADD COLUMN interest bigint NOT NULL DEFAULT 0 CHECK (interest >= 0 AND interest < total),
    ADD COLUMN bill_id uuid,
    ADD FOREIGN KEY (business_id, bill_id) REFERENCES documents (business_id, id),
    ADD CONSTRAINT instalment_plans_interest CHECK (interest = 0 OR bill_id IS NOT NULL);
"""

# A deposit is money that the shop owes until the crates come back. It meets the money, or the
# customer's dues, in 'clearing'.
POSTINGS = """
UNION ALL
SELECT m.business_id, m.id::text, 'crate_deposit', m.at, x.account, x.amount, NULL::uuid, m.id, '',
       'Deposit for ' || k.name
FROM crate_moves m JOIN crate_kinds k ON k.id = m.kind_id CROSS JOIN LATERAL (VALUES
    ('crate_deposits', -m.deposit),
    (CASE m.method WHEN 'kept' THEN 'other_income' ELSE 'clearing' END, m.deposit)
) x (account, amount) WHERE m.deposit <> 0
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    now = run("SELECT pg_get_viewdef('postings'::regclass)").fetchone()[0].rstrip().rstrip(";")
    run(f"CREATE OR REPLACE VIEW postings WITH (security_invoker = true) AS {now} {POSTINGS}")
