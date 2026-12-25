"""Counting by batch, and gas, labour and by-products in the cost of what the shop makes."""

from alembic import op

revision = "stock_more"
down_revision = "selling_more"

SCHEMA = r"""
ALTER TABLE stock_count_entries
    ADD COLUMN batch_id uuid,  -- or null for the item without a look at the batch
    ADD COLUMN moved boolean NOT NULL DEFAULT false,  -- a scan that was taken back here, to count it on another batch
    ADD FOREIGN KEY (business_id, batch_id) REFERENCES batches (business_id, id);
ALTER TABLE recipes ADD COLUMN other_cost bigint NOT NULL DEFAULT 0 CHECK (other_cost >= 0);  -- gas, labour and boxes for one making
GRANT UPDATE (other_cost) ON recipes TO retailerswish_app;
ALTER TABLE productions
    ADD COLUMN other_cost bigint NOT NULL DEFAULT 0 CHECK (other_cost >= 0),
    ADD COLUMN by_products jsonb NOT NULL DEFAULT '[]';  -- [{item_id, name, unit, qty, value}] that came out as well
"""


def upgrade():
    op.get_bind().connection.driver_connection.execute(SCHEMA)
