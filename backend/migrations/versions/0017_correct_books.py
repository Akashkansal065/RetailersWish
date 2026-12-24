"""Average cost, running stock totals, low-stock levels per store, and locked months."""

from alembic import op

revision = "books"
down_revision = "sign_in"

SCHEMA = r"""
-- items.cost stays the latest cost, which is what the next order will cost. Stock is
-- valued at the average. It keeps parts of a paisa, so that many units still add up.
ALTER TABLE items ADD COLUMN avg_cost numeric(20, 6) CHECK (avg_cost >= 0);
GRANT UPDATE (avg_cost) ON items TO retailerswish_app;
-- The average after the movement, so that old stock keeps its old value.
ALTER TABLE stock_moves ADD COLUMN avg_cost numeric(20, 6);
CREATE INDEX ON stock_moves (business_id, item_id, at);

-- What came in until now, at the cost it came in at.
UPDATE items i SET avg_cost = coalesce((
    SELECT sum(m.qty::numeric * m.cost) / sum(m.qty) FROM stock_moves m
    WHERE m.business_id = i.business_id AND m.item_id = i.id AND m.qty > 0
      AND m.kind IN ('opening', 'purchase') AND m.cost IS NOT NULL), i.cost)
WHERE i.cost IS NOT NULL;

-- The average follows from the stock movements, so it is not a change that anyone made.
DROP TRIGGER log_change ON items;
CREATE TRIGGER log_change AFTER INSERT OR DELETE ON items
    FOR EACH ROW EXECUTE FUNCTION log_change();
CREATE TRIGGER log_update AFTER UPDATE ON items FOR EACH ROW
    WHEN (to_jsonb(OLD) - 'avg_cost' IS DISTINCT FROM to_jsonb(NEW) - 'avg_cost')
    EXECUTE FUNCTION log_change();

-- The sum of stock_moves, so that nobody has to add up years of movements. Only the
-- trigger writes it.
CREATE TABLE stock_totals (
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    item_id     uuid NOT NULL,
    batch_id    uuid,
    qty         bigint NOT NULL,
    UNIQUE NULLS NOT DISTINCT (business_id, item_id, store_id, batch_id),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
) WITH (fillfactor = 80);
CREATE INDEX ON stock_totals (business_id, batch_id) WHERE batch_id IS NOT NULL;
INSERT INTO stock_totals
    SELECT business_id, store_id, item_id, batch_id, sum(qty) FROM stock_moves
    GROUP BY business_id, store_id, item_id, batch_id;
ALTER TABLE stock_totals ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON stock_totals USING (business_id = current_business());
CREATE POLICY own_store ON stock_totals AS RESTRICTIVE
    USING (current_store() IS NULL OR store_id = current_store());
GRANT SELECT ON stock_totals TO retailerswish_app;

-- Runs as the table owner, so the web server cannot write a total itself.
CREATE FUNCTION add_to_stock_totals() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    INSERT INTO stock_totals VALUES (NEW.business_id, NEW.store_id, NEW.item_id, NEW.batch_id, NEW.qty)
    ON CONFLICT (business_id, item_id, store_id, batch_id)
        DO UPDATE SET qty = stock_totals.qty + excluded.qty;
    RETURN NULL;
END $$;
CREATE TRIGGER add_to_totals AFTER INSERT ON stock_moves
    FOR EACH ROW EXECUTE FUNCTION add_to_stock_totals();

-- Where a store needs its own low-stock level, instead of the item's.
CREATE TABLE store_levels (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    item_id     uuid NOT NULL,
    low_stock   bigint NOT NULL CHECK (low_stock >= 0),
    UNIQUE (business_id, store_id, item_id),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
ALTER TABLE store_levels ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON store_levels USING (business_id = current_business());
CREATE POLICY own_store ON store_levels AS RESTRICTIVE
    USING (current_store() IS NULL OR store_id = current_store());
GRANT SELECT, INSERT, UPDATE (low_stock), DELETE ON store_levels TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON store_levels
    FOR EACH ROW EXECUTE FUNCTION log_change();

-- Nothing more is entered in the books up to and including this day.
ALTER TABLE businesses ADD COLUMN locked_until date;
GRANT UPDATE (locked_until) ON businesses TO retailerswish_app;
-- When a supplier bill counts for GST, if not on its own date.
ALTER TABLE documents ADD COLUMN tax_day date;
"""


def upgrade():
    op.get_bind().connection.driver_connection.execute(SCHEMA)
