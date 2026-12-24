"""GST on expenses, tax that the shop pays for its supplier (reverse charge), and repeating expenses."""

from alembic import op

revision = "expense_tax"
down_revision = "privacy"

SCHEMA = r"""
-- The GST on an expense. Its amount is in money_entries, and cancelling that cancels this.
CREATE TABLE expense_taxes (
    entry_id    uuid PRIMARY KEY REFERENCES money_entries (id),
    business_id uuid NOT NULL REFERENCES businesses (id),
    supplier    text NOT NULL,
    gstin       text,
    bill_number text NOT NULL,
    bill_day    date NOT NULL,
    tax_day     date NOT NULL,     -- when it counts for GST
    gst_bp      integer NOT NULL CHECK (gst_bp BETWEEN 0 AND 10000),
    taxable     bigint NOT NULL,
    cgst        bigint NOT NULL,
    sgst        bigint NOT NULL,
    igst        bigint NOT NULL,
    claimed     boolean NOT NULL,  -- the shop gets this tax back
    reverse     boolean NOT NULL   -- the shop pays this tax to the government, not to the supplier
);
CREATE INDEX ON expense_taxes (business_id, tax_day);
ALTER TABLE expense_taxes ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON expense_taxes USING (business_id = current_business());
GRANT SELECT, INSERT ON expense_taxes TO retailerswish_app;
CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON expense_taxes
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change();

-- Expenses that enter themselves every month.
CREATE TABLE repeating_expenses (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    category    text NOT NULL,
    amount      bigint NOT NULL CHECK (amount > 0),
    method      text NOT NULL CHECK (method IN ('cash', 'upi', 'card', 'bank')),
    note        text NOT NULL DEFAULT '',
    day         integer NOT NULL CHECK (day BETWEEN 1 AND 31),  -- or the last day of a shorter month
    next_on     date NOT NULL,
    active      boolean NOT NULL DEFAULT true,
    user_id     uuid NOT NULL,
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
ALTER TABLE repeating_expenses ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON repeating_expenses USING (business_id = current_business());
CREATE POLICY own_store ON repeating_expenses AS RESTRICTIVE
    USING (current_store() IS NULL OR store_id = current_store());
GRANT SELECT, INSERT, UPDATE (next_on, active) ON repeating_expenses TO retailerswish_app;
-- The date moves on by itself every month, which nobody has to see in the history.
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OF active OR DELETE ON repeating_expenses
    FOR EACH ROW EXECUTE FUNCTION log_change();
"""

# Moves the tax out of the expense, or adds the tax that the shop owes itself. A cancelled
# expense does the opposite on the day it was cancelled.
POSTINGS = """
UNION ALL
SELECT t.business_id, t.entry_id::text || CASE WHEN m.reverses IS NULL THEN '' ELSE ':x' END, 'expense',
       m.at, x.account, CASE WHEN m.reverses IS NULL THEN 1 ELSE -1 END * x.amount, NULL::uuid,
       m.id, t.bill_number, t.supplier
FROM expense_taxes t JOIN money_entries e ON e.id = t.entry_id
JOIN money_entries m ON m.id = e.id OR m.reverses = e.id
CROSS JOIN LATERAL (VALUES
    (CASE WHEN t.claimed THEN 'in_cgst' ELSE 'expense:' || e.category END, t.cgst),
    (CASE WHEN t.claimed THEN 'in_sgst' ELSE 'expense:' || e.category END, t.sgst),
    (CASE WHEN t.claimed THEN 'in_igst' ELSE 'expense:' || e.category END, t.igst),
    (CASE WHEN t.reverse THEN 'reverse_due' ELSE 'expense:' || e.category END, -(t.cgst + t.sgst + t.igst))
) x (account, amount) WHERE x.amount <> 0 AND (t.claimed OR t.reverse)
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    now = run("SELECT pg_get_viewdef('postings'::regclass)").fetchone()[0].rstrip().rstrip(";")
    run(f"CREATE OR REPLACE VIEW postings WITH (security_invoker = true) AS {now} {POSTINGS}")
