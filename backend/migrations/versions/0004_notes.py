"""Credit and debit notes without goods, store credit and gift vouchers.

A note corrects the value of an earlier bill or purchase and moves no stock.
A voucher is money the shop owes to whoever holds its code. It comes from a return
(store credit) or is sold (gift voucher), and is spent on bills.
"""

from alembic import op

revision = "0004"
down_revision = "0003"

LEDGERS = ["vouchers", "voucher_entries"]

SCHEMA = r"""
ALTER TABLE businesses ADD COLUMN credit_days integer NOT NULL DEFAULT 0
    CHECK (credit_days BETWEEN 0 AND 3650);  -- how long store credit lasts, 0 for ever
GRANT UPDATE (credit_days) ON businesses TO retailerswish_app;

ALTER TABLE documents
    DROP CONSTRAINT documents_kind_check,
    ADD CONSTRAINT documents_kind_check CHECK (kind IN (
        'sale', 'sale_return', 'sale_credit', 'sale_debit',
        'purchase', 'purchase_return', 'purchase_credit', 'purchase_debit')),
    DROP CONSTRAINT documents_check1,
    ADD CONSTRAINT documents_original_check
        CHECK ((kind IN ('sale', 'purchase')) = (original_id IS NULL));
-- A note has lines that change the value and not the quantity.
ALTER TABLE document_lines
    DROP CONSTRAINT document_lines_qty_check,
    ADD CONSTRAINT document_lines_qty_check CHECK (qty >= 0);

ALTER TABLE money_entries
    DROP CONSTRAINT money_entries_kind_check,
    ADD CONSTRAINT money_entries_kind_check CHECK (kind IN
        ('sale', 'refund', 'purchase', 'customer_payment', 'supplier_payment', 'expense',
         'voucher', 'reversal')),
    ADD COLUMN voucher_id uuid;

CREATE TABLE vouchers (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses (id),
    code        text NOT NULL CHECK (code ~ '^[0-9]{12}$'),
    kind        text NOT NULL CHECK (kind IN ('credit', 'gift')),
    party_name  text NOT NULL DEFAULT '',
    expires     date,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    UNIQUE (business_id, code),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);

-- What is left on a voucher is the sum of amount. It may go below zero when two
-- counters without internet take the same voucher.
CREATE TABLE voucher_entries (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    voucher_id  uuid NOT NULL,
    amount      bigint NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('issued', 'used', 'cancelled')),
    document_id uuid,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, voucher_id) REFERENCES vouchers (business_id, id),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON voucher_entries (business_id, voucher_id) INCLUDE (amount);
CREATE INDEX ON voucher_entries (business_id, document_id) WHERE document_id IS NOT NULL;

ALTER TABLE money_entries
    ADD FOREIGN KEY (business_id, voucher_id) REFERENCES vouchers (business_id, id);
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
