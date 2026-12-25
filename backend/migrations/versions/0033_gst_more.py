"""Exempt goods apart from nil-rated ones, credit that is given back, invoices to oneself under reverse
charge, tax taken off what the shop pays, and asking several suppliers for a price."""

from alembic import op

revision = "gst_more"
down_revision = "money_more"

SCHEMA = r"""
ALTER TABLE items ADD COLUMN no_gst text NOT NULL DEFAULT 'nil' CHECK (no_gst IN ('nil', 'exempt', 'outside'));  -- why, when its rate is 0
GRANT UPDATE (no_gst) ON items TO retailerswish_app;
ALTER TABLE businesses ADD COLUMN hsn_digits smallint NOT NULL DEFAULT 4 CHECK (hsn_digits IN (4, 6));
GRANT UPDATE (hsn_digits) ON businesses TO retailerswish_app;
ALTER TABLE expense_taxes ADD COLUMN own_number text NOT NULL DEFAULT '';  -- of the shop's own invoice, when the supplier has no GSTIN

-- Credit on purchases that the shop has to give back, such as for goods that it sells without GST.
CREATE TABLE credit_reversals (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    day         date NOT NULL,  -- the last day of the month
    cgst        bigint NOT NULL CHECK (cgst >= 0),
    sgst        bigint NOT NULL CHECK (sgst >= 0),
    igst        bigint NOT NULL CHECK (igst >= 0),
    note        text NOT NULL,
    user_id     uuid NOT NULL,
    CHECK (cgst + sgst + igst > 0),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
GRANT SELECT, INSERT, DELETE ON credit_reversals TO retailerswish_app;

-- What the shop takes off for income tax when it pays rent, contractors and the like. The rates and
-- limits are the shop's own, because the law changes them and the accountant decides.
CREATE TABLE tds_kinds (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    code        text NOT NULL DEFAULT '',
    rate_bp     integer NOT NULL CHECK (rate_bp BETWEEN 1 AND 10000),
    no_pan_bp   integer NOT NULL DEFAULT 2000 CHECK (no_pan_bp BETWEEN 1 AND 10000),
    one_limit   bigint NOT NULL DEFAULT 0 CHECK (one_limit >= 0),   -- a payment above this, or
    year_limit  bigint NOT NULL DEFAULT 0 CHECK (year_limit >= 0),  -- all payments of the year above this
    active      boolean NOT NULL DEFAULT true,
    UNIQUE (business_id, id),
    UNIQUE (business_id, name)
);
GRANT SELECT, INSERT, UPDATE (name, code, rate_bp, no_pan_bp, one_limit, year_limit, active) ON tds_kinds TO retailerswish_app;
CREATE TABLE tds_payments (
    id          uuid PRIMARY KEY REFERENCES money_entries (id),  -- the expense
    business_id uuid NOT NULL,
    kind_id     uuid NOT NULL,
    payee       text NOT NULL,
    pan         text NOT NULL DEFAULT '',
    paid        bigint NOT NULL CHECK (paid > 0),       -- before the tax is taken off, and without GST
    tds         bigint NOT NULL CHECK (tds >= 0),
    FOREIGN KEY (business_id, kind_id) REFERENCES tds_kinds (business_id, id)
);
CREATE INDEX ON tds_payments (business_id, kind_id);
GRANT SELECT, INSERT ON tds_payments TO retailerswish_app;

CREATE TABLE price_asks (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    lines       jsonb NOT NULL,                 -- [{item_id, name, unit, qty}]
    answers     jsonb NOT NULL DEFAULT '[]',    -- [{supplier_id, name, prices: {item_id: paise}}]
    note        text NOT NULL DEFAULT '',
    closed      boolean NOT NULL DEFAULT false,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
GRANT SELECT, INSERT, UPDATE (answers, closed) ON price_asks TO retailerswish_app;
"""

POSTINGS = """
UNION ALL
SELECT r.business_id, r.id::text, 'credit_reversal', (r.day + time '12:00') AT TIME ZONE 'Asia/Kolkata', x.account, x.amount,
       NULL::uuid, r.id, '', r.note
FROM credit_reversals r CROSS JOIN LATERAL (VALUES
    ('expense:GST that cannot be claimed', r.cgst + r.sgst + r.igst), ('in_cgst', -r.cgst), ('in_sgst', -r.sgst), ('in_igst', -r.igst)
) x (account, amount) WHERE x.amount <> 0
UNION ALL
SELECT t.business_id, t.id || s.suffix, 'expense', coalesce(c.at, m.at), x.account, s.sign * x.sign * t.tds, NULL::uuid, t.id, '',
       'Tax taken off, ' || t.payee
FROM tds_payments t JOIN money_entries m ON m.id = t.id
JOIN (VALUES ('', 1), (':x', -1)) s (suffix, sign) ON true
LEFT JOIN money_entries c ON c.reverses = m.id AND s.sign = -1
CROSS JOIN LATERAL (VALUES ('expense:' || m.category, 1), ('tds_due', -1)) x (account, sign)
WHERE t.tds > 0 AND (s.sign = 1 OR c.id IS NOT NULL)
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in ("credit_reversals", "tds_kinds", "tds_payments", "price_asks"):
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
    for table in ("credit_reversals", "tds_kinds", "price_asks"):
        run(f"CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION log_change()")
    run("CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON tds_payments "
        "FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()")
    now = run("SELECT pg_get_viewdef('postings'::regclass)").fetchone()[0].rstrip().rstrip(";")
    run(f"CREATE OR REPLACE VIEW postings WITH (security_invoker = true) AS {now} {POSTINGS}")
