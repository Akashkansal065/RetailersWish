"""Labels from a weighing scale, and bulk goods repacked into packets."""

from alembic import op

revision = "scales"
down_revision = "expense_tax"

SCHEMA = r"""
-- A scale prints: two digits of prefix, five of the item, five of the weight or price, and
-- a check digit. 20 is left out because the shop's own barcodes start with it.
ALTER TABLE businesses
    ADD COLUMN scale_prefix text NOT NULL DEFAULT '' CHECK (scale_prefix ~ '^(2[1-9])?$'),
    ADD COLUMN scale_holds text NOT NULL DEFAULT 'weight' CHECK (scale_holds IN ('weight', 'price'));
GRANT UPDATE (scale_prefix, scale_holds) ON businesses TO retailerswish_app;
ALTER TABLE items ADD COLUMN scale_code text CHECK (scale_code ~ '^[0-9]{5}$');
CREATE UNIQUE INDEX ON items (business_id, scale_code);
GRANT UPDATE (scale_code) ON items TO retailerswish_app;

ALTER TABLE stock_moves
    DROP CONSTRAINT stock_moves_kind_check,
    ADD CONSTRAINT stock_moves_kind_check CHECK (kind IN ('opening', 'adjustment', 'sale', 'sale_return',
        'purchase', 'purchase_return', 'transfer_out', 'transfer_in', 'repack'));
CREATE TABLE repacks (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    from_item   uuid NOT NULL,
    from_qty    bigint NOT NULL CHECK (from_qty > 0),
    to_item     uuid NOT NULL,
    to_qty      bigint NOT NULL CHECK (to_qty > 0),
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    CHECK (from_item <> to_item),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, from_item) REFERENCES items (business_id, id),
    FOREIGN KEY (business_id, to_item) REFERENCES items (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON repacks (business_id, at);
ALTER TABLE repacks ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON repacks USING (business_id = current_business());
CREATE POLICY own_store ON repacks AS RESTRICTIVE USING (current_store() IS NULL OR store_id = current_store());
GRANT SELECT, INSERT ON repacks TO retailerswish_app;
CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON repacks
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change();
"""


def upgrade():
    op.get_bind().connection.driver_connection.execute(SCHEMA)
