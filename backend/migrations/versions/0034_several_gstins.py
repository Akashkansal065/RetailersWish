"""Stores with a GSTIN of their own, such as in another state. Goods that go from one GSTIN of the
business to another are a sale for the law, so such a transfer has GST and is an invoice."""

from alembic import op

revision = "several_gstins"
down_revision = "gst_more"

SCHEMA = r"""
ALTER TABLE stores ADD COLUMN gstin text;  -- empty means the GSTIN of the business
GRANT INSERT (gstin), UPDATE (gstin) ON stores TO retailerswish_app;

-- What each store writes on its bills.
CREATE VIEW store_tax WITH (security_invoker = true) AS
SELECT s.id, s.business_id, coalesce(s.gstin, b.gstin) AS gstin,
       CASE WHEN s.gstin IS NULL THEN b.state_code ELSE left(s.gstin, 2) END AS state_code
FROM stores s JOIN businesses b ON b.id = s.business_id;
GRANT SELECT ON store_tax TO retailerswish_app;

-- Both are filled in only when they differ, and stay as they were on the day.
ALTER TABLE transfers ADD COLUMN gstin text, ADD COLUMN to_gstin text, ADD CHECK ((gstin IS NULL) = (to_gstin IS NULL));
ALTER TABLE transfer_lines
    ADD COLUMN gst_bp  integer NOT NULL DEFAULT 0,
    ADD COLUMN taxable bigint NOT NULL DEFAULT 0,
    ADD COLUMN cgst    bigint NOT NULL DEFAULT 0,
    ADD COLUMN sgst    bigint NOT NULL DEFAULT 0,
    ADD COLUMN igst    bigint NOT NULL DEFAULT 0;

-- The GST of what arrived. On goods that got lost it cannot be claimed (section 17(5)(h) of the CGST Act).
CREATE VIEW transfer_credit WITH (security_invoker = true) AS
SELECT l.business_id, l.transfer_id, l.line, l.gst_bp,
       round(l.taxable * g.qty / l.qty::numeric)::bigint AS taxable, round(l.cgst * g.qty / l.qty::numeric)::bigint AS cgst,
       round(l.sgst * g.qty / l.qty::numeric)::bigint AS sgst, round(l.igst * g.qty / l.qty::numeric)::bigint AS igst
FROM transfer_lines l JOIN transfer_receipt_lines g USING (transfer_id, line);
GRANT SELECT ON transfer_credit TO retailerswish_app;

ALTER TABLE document_codes ALTER COLUMN document_id DROP NOT NULL, ADD COLUMN transfer_id uuid,
    ADD FOREIGN KEY (business_id, transfer_id) REFERENCES transfers (business_id, id),
    ADD CHECK (num_nonnulls(document_id, transfer_id) = 1);
CREATE INDEX ON document_codes (business_id, transfer_id, kind, seq) WHERE transfer_id IS NOT NULL;

-- Whose list or credit it is. Empty means the GSTIN of the business.
ALTER TABLE gst_files ADD COLUMN gstin text;
ALTER TABLE credit_reversals ADD COLUMN gstin text;
"""

POSTINGS = """
UNION ALL
SELECT t.business_id, t.id || s.suffix, 'transfer', CASE WHEN s.suffix = '' THEN t.at ELSE r.at END, x.account, s.sign * x.amount,
       NULL::uuid, t.id, t.number, 'GST on goods for another store'
FROM transfers t JOIN (VALUES ('', 1), (':x', -1)) s (suffix, sign) ON true
LEFT JOIN transfer_receipts r ON r.transfer_id = t.id AND r.cancelled
CROSS JOIN LATERAL (SELECT coalesce(sum(cgst), 0)::bigint AS cgst, coalesce(sum(sgst), 0)::bigint AS sgst, coalesce(sum(igst), 0)::bigint AS igst
                    FROM transfer_lines l WHERE l.transfer_id = t.id) l
CROSS JOIN LATERAL (VALUES ('gst_on_way', l.cgst + l.sgst + l.igst), ('out_cgst', -l.cgst), ('out_sgst', -l.sgst), ('out_igst', -l.igst)) x (account, amount)
WHERE t.gstin IS NOT NULL AND x.amount <> 0 AND (s.suffix = '' OR r.transfer_id IS NOT NULL)
UNION ALL
SELECT t.business_id, t.id || ':in', 'transfer', r.at, x.account, x.amount, NULL::uuid, t.id, t.number, 'GST on goods from another store'
FROM transfers t JOIN transfer_receipts r ON r.transfer_id = t.id AND NOT r.cancelled
CROSS JOIN LATERAL (SELECT coalesce(sum(cgst + sgst + igst), 0)::bigint AS tax FROM transfer_lines l WHERE l.transfer_id = t.id) l
CROSS JOIN LATERAL (SELECT coalesce(sum(cgst), 0)::bigint AS cgst, coalesce(sum(sgst), 0)::bigint AS sgst, coalesce(sum(igst), 0)::bigint AS igst
                    FROM transfer_credit c WHERE c.transfer_id = t.id) c
CROSS JOIN LATERAL (VALUES ('gst_on_way', -l.tax), ('in_cgst', c.cgst), ('in_sgst', c.sgst), ('in_igst', c.igst),
    ('expense:GST that cannot be claimed', l.tax - c.cgst - c.sgst - c.igst)) x (account, amount)
WHERE t.gstin IS NOT NULL AND x.amount <> 0
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    now = run("SELECT pg_get_viewdef('postings'::regclass)").fetchone()[0].rstrip().rstrip(";")
    run(f"CREATE OR REPLACE VIEW postings WITH (security_invoker = true) AS {now} {POSTINGS}")
