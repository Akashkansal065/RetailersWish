"""Sizes and colours, categories and brands.

Each size and colour is an item of its own, with its own barcode, price and stock.
The style is the name that they share.
"""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    op.get_bind().connection.driver_connection.execute(r"""
    ALTER TABLE items
        ADD COLUMN style text NOT NULL DEFAULT '',
        ADD COLUMN size text NOT NULL DEFAULT '',
        ADD COLUMN colour text NOT NULL DEFAULT '',
        ADD COLUMN category text NOT NULL DEFAULT '',
        ADD COLUMN brand text NOT NULL DEFAULT '',
        ADD CHECK (style <> '' OR (size = '' AND colour = ''));
    CREATE UNIQUE INDEX items_style_key ON items
        (business_id, lower(style), lower(size), lower(colour)) WHERE style <> '';
    GRANT UPDATE (style, size, colour, category, brand) ON items TO retailerswish_app;
    """)
