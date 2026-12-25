"""Cheques that wait, more than one bank account for payments, setting dues off against each other,
monthly limits for expenses, and dates of equipment that somebody has to remember."""

from alembic import op

revision = "money_more"
down_revision = "stock_more"

SCHEMA = r"""
-- Another bank account than the main one, as an account of the shop's own.
ALTER TABLE money_entries
    ADD COLUMN account uuid,
    ADD FOREIGN KEY (business_id, account) REFERENCES accounts (business_id, id),
    ADD CHECK (account IS NULL OR method <> 'cash');

ALTER TABLE party_entries
    DROP CONSTRAINT party_entries_kind_check,
    ADD CONSTRAINT party_entries_kind_check CHECK (kind IN
        ('opening', 'document', 'payment', 'reversal', 'deposit', 'let_go', 'set_off'));
ALTER TABLE parties
    ADD COLUMN same_as uuid,  -- the supplier who is the same person as this customer
    ADD FOREIGN KEY (business_id, same_as) REFERENCES parties (business_id, id),
    ADD UNIQUE (business_id, same_as),
    ADD CHECK (same_as IS NULL OR kind = 'customer');
GRANT UPDATE (same_as) ON parties TO retailerswish_app;

-- Dues change when a cheque goes to the bank, and come back when it bounces.
CREATE TABLE cheques (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    party_id    uuid NOT NULL,
    number      text NOT NULL,
    bank        text NOT NULL DEFAULT '',  -- of whoever wrote it
    day         date NOT NULL,             -- on the cheque
    amount      bigint NOT NULL CHECK (amount > 0),
    note        text NOT NULL DEFAULT '',
    state       text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'banked', 'bounced', 'cancelled')),
    changed_on  date,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON cheques (business_id, state, day);
GRANT SELECT, INSERT, UPDATE (state, changed_on) ON cheques TO retailerswish_app;

CREATE TABLE expense_limits (
    business_id uuid NOT NULL REFERENCES businesses (id),
    id          uuid PRIMARY KEY,
    category    text NOT NULL,
    amount      bigint NOT NULL CHECK (amount > 0),  -- for a month
    UNIQUE (business_id, category)
);
GRANT SELECT, INSERT, UPDATE (amount), DELETE ON expense_limits TO retailerswish_app;
ALTER TABLE assets
    ADD COLUMN service_on date,
    ADD COLUMN warranty_until date,
    ADD COLUMN insured_until date;
GRANT UPDATE (service_on, warranty_until, insured_until) ON assets TO retailerswish_app;
"""

# Money of another bank account leaves the main one again, so that each has its own balance.
POSTINGS = """
UNION ALL
SELECT m.business_id, coalesce(m.document_id, m.party_entry_id, m.voucher_id, o.document_id, o.party_entry_id, o.voucher_id, o.id, m.id)::text
           || CASE WHEN o.id IS NULL THEN '' ELSE ':x' END,
       coalesce(o.kind, m.kind), m.at, x.account, x.sign * m.amount, NULL::uuid, m.id, '', m.note
FROM money_entries m LEFT JOIN money_entries o ON o.id = m.reverses
CROSS JOIN LATERAL (VALUES (m.method, -1), (m.account::text, 1)) x (account, sign)
WHERE m.account IS NOT NULL
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in ("cheques", "expense_limits"):
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
        run(f"CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION log_change()")
    run("CREATE POLICY own_store ON cheques AS RESTRICTIVE USING (current_store() IS NULL OR store_id = current_store())")
    now = run("SELECT pg_get_viewdef('postings'::regclass)").fetchone()[0].rstrip().rstrip(";")
    run(f"CREATE OR REPLACE VIEW postings WITH (security_invoker = true) AS {now} {POSTINGS}")
