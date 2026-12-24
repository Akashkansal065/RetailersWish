"""Double-entry books, journal entries, and matching with the bank statement."""

from alembic import op

revision = "0010"
down_revision = "0009"

LEDGERS = ["journals", "journal_lines", "bank_lines", "bank_marks"]

SCHEMA = r"""
-- What one unit cost when the goods moved, so that old stock keeps its old value.
ALTER TABLE stock_moves ADD COLUMN cost bigint;

-- Accounts that the shop adds. The built-in ones are listed in app/accounts.py.
CREATE TABLE accounts (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    grp         text NOT NULL,
    active      boolean NOT NULL DEFAULT true,
    UNIQUE (business_id, id)
);
CREATE UNIQUE INDEX ON accounts (business_id, lower(name));
ALTER TABLE accounts ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON accounts USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (name, active) ON accounts TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON accounts
    FOR EACH ROW EXECUTE FUNCTION log_change();

CREATE TABLE journals (
    id           uuid PRIMARY KEY,
    business_id  uuid NOT NULL,
    number       text NOT NULL,
    at           timestamptz NOT NULL,       -- the date in the books
    note         text NOT NULL DEFAULT '',
    reverses     uuid UNIQUE REFERENCES journals (id),
    user_id      uuid NOT NULL,
    made_at      timestamptz NOT NULL DEFAULT now(),
    request_hash bytea NOT NULL,
    UNIQUE (business_id, id),
    UNIQUE (business_id, number),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
-- A positive amount is a debit and a negative one a credit. The lines add up to nothing.
CREATE TABLE journal_lines (
    business_id uuid NOT NULL,
    journal_id  uuid NOT NULL,
    line        integer NOT NULL,
    account     text NOT NULL,
    amount      bigint NOT NULL CHECK (amount <> 0),
    PRIMARY KEY (journal_id, line),
    FOREIGN KEY (business_id, journal_id) REFERENCES journals (business_id, id)
);
CREATE INDEX ON journals (business_id, at);

ALTER TABLE money_entries
    DROP CONSTRAINT money_entries_kind_check,
    ADD CONSTRAINT money_entries_kind_check CHECK (kind IN
        ('sale', 'refund', 'purchase', 'customer_payment', 'supplier_payment', 'expense',
         'voucher', 'journal', 'reversal')),
    ADD COLUMN journal_id uuid,
    ADD FOREIGN KEY (business_id, journal_id) REFERENCES journals (business_id, id);

CREATE TABLE bank_lines (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    account     text NOT NULL,
    day         date NOT NULL,
    text        text NOT NULL,
    amount      bigint NOT NULL CHECK (amount <> 0),  -- money in is positive
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON bank_lines (business_id, account, day);
-- The newest mark of a statement line says what became of it.
CREATE TABLE bank_marks (
    seq          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id  uuid NOT NULL,
    bank_line_id uuid NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('matched', 'open', 'ignored')),
    entries      uuid[] NOT NULL DEFAULT '{}',  -- money entries and journals
    user_id      uuid NOT NULL,
    at           timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, bank_line_id) REFERENCES bank_lines (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON bank_marks (business_id, bank_line_id, seq);

-- The books: every amount as a debit (positive) or credit (negative) to an account.
-- Nothing is stored twice, so the books cannot differ from the bills. The rows of
-- each voucher add up to nothing. A bill meets its payments in 'clearing', which is
-- also nothing unless a payment is missing.
CREATE VIEW postings WITH (security_invoker = true) AS
WITH money AS (
    SELECT m.*, coalesce(o.kind, m.kind) AS first_kind, coalesce(o.id, m.id) AS first_id,
        coalesce(m.document_id, m.party_entry_id, m.voucher_id, o.document_id, o.party_entry_id,
                 o.voucher_id, o.id, m.id)::text
            || CASE WHEN o.id IS NULL THEN '' ELSE ':x' END AS voucher
    FROM money_entries m LEFT JOIN money_entries o ON o.id = m.reverses
    WHERE m.kind <> 'journal'
), docs AS (
    SELECT d.*,
        CASE WHEN kind IN ('sale', 'purchase', 'sale_debit', 'purchase_debit') THEN 1 ELSE -1 END
            * CASE WHEN kind LIKE 'sale%' THEN -1 ELSE 1 END AS sign,
        CASE WHEN kind LIKE 'sale%' THEN 'out' ELSE 'in' END AS side,
        -- Tax that a shop cannot claim is a cost, and a late credit note leaves the tax as it was.
        CASE WHEN gst_scheme = 'regular'
              AND NOT 'After the GST cut-off, so it does not lower GST' = ANY (flags)
             THEN 1 ELSE 0 END AS taxed
    FROM documents d
)
SELECT d.business_id, d.id::text AS voucher, d.kind AS source, d.at, x.account,
       d.sign * x.amount AS amount, NULL::uuid AS party_id, d.id AS ref, d.number, d.party_name AS note
FROM docs d CROSS JOIN LATERAL (VALUES
    (CASE d.side WHEN 'out' THEN 'sales' ELSE 'purchases' END,
     d.taxable + (1 - d.taxed) * (d.cgst + d.sgst + d.igst)),
    (d.side || '_cgst', d.taxed * d.cgst), (d.side || '_sgst', d.taxed * d.sgst),
    (d.side || '_igst', d.taxed * d.igst), ('round_off', d.round_off), ('clearing', -d.total)
) x (account, amount) WHERE x.amount <> 0
UNION ALL
SELECT m.business_id, m.voucher, m.first_kind, m.at, x.account, x.amount, NULL, m.id, '', m.note
FROM money m CROSS JOIN LATERAL (VALUES
    (m.method, m.amount),
    (CASE WHEN m.first_kind <> 'expense' THEN 'clearing'
          -- The Expenses screen offers these two, and neither is an expense.
          WHEN m.category = 'Cash taken by owner' THEN 'drawings'
          WHEN m.category = 'Cash put in the bank' THEN 'bank'
          ELSE 'expense:' || m.category END, -m.amount)
) x (account, amount)
UNION ALL
SELECT e.business_id,
       CASE WHEN e.reverses IS NOT NULL THEN e.reverses || ':x' ELSE coalesce(e.document_id, e.id)::text END,
       CASE WHEN e.kind = 'opening' THEN 'opening' ELSE p.kind || '_payment' END, e.at, x.account,
       CASE p.kind WHEN 'customer' THEN 1 ELSE -1 END * x.sign * e.amount, x.party, e.id, '',
       CASE e.kind WHEN 'opening' THEN 'Opening balance of ' || p.name ELSE p.name END
FROM party_entries e JOIN parties p ON p.id = e.party_id CROSS JOIN LATERAL (VALUES
    (p.kind || 's', 1, e.party_id),
    (CASE e.kind WHEN 'opening' THEN 'opening' ELSE 'clearing' END, -1, NULL)
) x (account, sign, party)
UNION ALL
SELECT e.business_id,
       coalesce(e.document_id, e.voucher_id) || CASE e.kind WHEN 'cancelled' THEN ':x' ELSE '' END,
       'voucher', e.at, x.account, x.amount, NULL, e.id, '', 'Voucher ' || v.code
FROM voucher_entries e JOIN vouchers v ON v.id = e.voucher_id
CROSS JOIN LATERAL (VALUES ('vouchers', -e.amount), ('clearing', e.amount)) x (account, amount)
UNION ALL
SELECT e.business_id, e.document_id::text, 'points', e.at, x.account, x.amount, NULL, e.id, '', 'Points used'
FROM point_entries e
CROSS JOIN LATERAL (VALUES ('points', e.amount), ('clearing', -e.amount)) x (account, amount)
WHERE e.kind = 'used' AND e.amount <> 0
UNION ALL
SELECT c.business_id, c.id::text, 'closing', c.at, x.account, x.amount, NULL, c.id, '', 'Cash closing'
FROM cash_closings c CROSS JOIN LATERAL (VALUES
    ('cash', c.kept - c.expected), ('safe', c.counted - c.kept), ('cash_short', c.expected - c.counted)
) x (account, amount) WHERE x.amount <> 0
UNION ALL
SELECT s.business_id, s.id::text, 'opening', s.at, x.account, x.sign * s.value, NULL, s.id, '',
       'Opening stock of ' || s.name
FROM (
    SELECT m.business_id, m.id, m.at, i.name, round(m.qty * coalesce(m.cost, (
        SELECT n.cost FROM stock_moves n WHERE n.business_id = m.business_id
          AND n.item_id = m.item_id AND n.cost IS NOT NULL ORDER BY n.at LIMIT 1), i.cost, 0) / 1000.0
        )::bigint AS value
    FROM stock_moves m JOIN items i ON i.id = m.item_id WHERE m.kind = 'opening'
) s CROSS JOIN LATERAL (VALUES ('opening_stock', 1), ('opening', -1)) x (account, sign)
WHERE s.value <> 0
UNION ALL
SELECT j.business_id, j.id::text, 'journal', j.at, l.account, l.amount, NULL, j.id, j.number, j.note
FROM journals j JOIN journal_lines l ON l.journal_id = j.id;
GRANT SELECT ON postings TO retailerswish_app;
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
