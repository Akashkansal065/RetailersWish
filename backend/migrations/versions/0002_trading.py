"""Items, stock, customers and suppliers, sales, purchases and money.

Amounts are whole paise and quantities are whole thousandths of a unit, so sums
are exact on the server and in the browser.

Two kinds of table:

* Records people edit (items, parties) write to the change log.
* Ledgers (documents, stock_moves, party_entries and so on) only ever grow. They
  hold who and when themselves, and a trigger refuses any edit. A mistake is
  corrected by a return or a reversing entry.
"""

from alembic import op

revision = "0002"
down_revision = "0001"

EDITED = ["items", "parties"]
LEDGERS = [
    "counters", "documents", "document_lines", "stock_moves", "party_entries",
    "money_entries", "cash_closings",
]

SCHEMA = r"""
ALTER TABLE businesses
    ADD COLUMN gst_scheme text NOT NULL DEFAULT 'unregistered'
        CHECK (gst_scheme IN ('regular', 'composition', 'unregistered')),
    ADD COLUMN state_code text NOT NULL DEFAULT '' CHECK (state_code ~ '^([0-9]{2})?$'),
    ADD COLUMN phone text NOT NULL DEFAULT '',
    ADD COLUMN bill_footer text NOT NULL DEFAULT '',
    ADD COLUMN discount_limit integer NOT NULL DEFAULT 10
        CHECK (discount_limit BETWEEN 0 AND 100),
    ADD CHECK (gst_scheme = 'unregistered' OR gstin IS NOT NULL),
    ADD CHECK (gstin IS NULL OR state_code = left(gstin, 2));
GRANT UPDATE (gst_scheme, state_code, phone, bill_footer, discount_limit)
    ON businesses TO retailerswish_app;

CREATE TABLE items (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    barcode     text,
    unit        text NOT NULL DEFAULT 'PCS',
    hsn         text NOT NULL DEFAULT '',
    gst_bp      integer NOT NULL DEFAULT 0 CHECK (gst_bp BETWEEN 0 AND 10000),
    price       bigint NOT NULL CHECK (price >= 0),        -- selling price, tax included
    mrp         bigint CHECK (mrp >= 0),
    cost        bigint CHECK (cost >= 0),                  -- latest cost of one unit
    low_stock   bigint NOT NULL DEFAULT 0 CHECK (low_stock >= 0),
    active      boolean NOT NULL DEFAULT true,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    UNIQUE (business_id, barcode)
);
CREATE UNIQUE INDEX ON items (business_id, lower(name));

CREATE TABLE parties (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses (id),
    kind        text NOT NULL CHECK (kind IN ('customer', 'supplier')),
    name        text NOT NULL,
    phone       text NOT NULL DEFAULT '',
    gstin       text,
    address     text NOT NULL DEFAULT '',
    active      boolean NOT NULL DEFAULT true,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id)
);
CREATE INDEX ON parties (business_id, kind);

-- One row per device that takes a counter. A replaced or wiped device gets a new
-- code, so it can never print a bill number that an older device used.
CREATE TABLE counters (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    code        text NOT NULL,
    name        text NOT NULL,
    device_id   uuid NOT NULL,
    user_id     uuid NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, code),
    UNIQUE (business_id, device_id, name),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);

-- Last number used by documents that the server numbers.
CREATE TABLE number_series (
    business_id uuid NOT NULL REFERENCES businesses (id),
    prefix      text NOT NULL,
    year        text NOT NULL,
    last        integer NOT NULL,
    PRIMARY KEY (business_id, prefix, year)
);

CREATE TABLE documents (
    id           uuid PRIMARY KEY,
    business_id  uuid NOT NULL,
    store_id     uuid NOT NULL,
    kind         text NOT NULL
        CHECK (kind IN ('sale', 'sale_return', 'purchase', 'purchase_return')),
    number       text NOT NULL CHECK (length(number) <= 16),
    at           timestamptz NOT NULL,
    received_at  timestamptz NOT NULL DEFAULT now(),
    user_id      uuid NOT NULL,
    party_id     uuid,
    party_name   text NOT NULL DEFAULT '',
    party_gstin  text,
    place        text NOT NULL DEFAULT '',   -- state code of the place of supply
    gst_scheme   text NOT NULL,
    original_id  uuid,                       -- the bill that a return is against
    supplier_ref text,                       -- the number on the supplier's own bill
    supplier_date date,
    discount     bigint NOT NULL,
    taxable      bigint NOT NULL,
    cgst         bigint NOT NULL,
    sgst         bigint NOT NULL,
    igst         bigint NOT NULL,
    round_off    bigint NOT NULL,
    total        bigint NOT NULL CHECK (total >= 0),
    note         text NOT NULL DEFAULT '',
    flags        text[] NOT NULL DEFAULT '{}',  -- things the owner should look at
    request_hash bytea NOT NULL,
    CHECK (total = taxable + cgst + sgst + igst + round_off),
    CHECK ((kind LIKE '%return') = (original_id IS NOT NULL)),
    UNIQUE (business_id, id),
    UNIQUE (business_id, kind, number),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, original_id) REFERENCES documents (business_id, id)
);
CREATE INDEX ON documents (business_id, kind, at);
CREATE INDEX ON documents (business_id, original_id) WHERE original_id IS NOT NULL;
CREATE INDEX ON documents (business_id, party_id) WHERE party_id IS NOT NULL;

CREATE TABLE document_lines (
    business_id  uuid NOT NULL,
    document_id  uuid NOT NULL,
    line         integer NOT NULL,
    item_id      uuid NOT NULL,
    name         text NOT NULL,
    hsn          text NOT NULL,
    unit         text NOT NULL,
    gst_bp       integer NOT NULL,
    qty          bigint NOT NULL CHECK (qty > 0),
    price        bigint NOT NULL,            -- with tax on sales, before tax on purchases
    discount     bigint NOT NULL CHECK (discount >= 0),
    taxable      bigint NOT NULL,
    cgst         bigint NOT NULL,
    sgst         bigint NOT NULL,
    igst         bigint NOT NULL,
    total        bigint NOT NULL,
    cost         bigint,                     -- of one unit when it was sold, if known
    PRIMARY KEY (document_id, line),
    CHECK (total = taxable + cgst + sgst + igst),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
CREATE INDEX ON document_lines (business_id, item_id);

-- Stock on hand is the sum of qty. It may go below zero when offline counters
-- sell the same last piece.
CREATE TABLE stock_moves (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    item_id     uuid NOT NULL,
    qty         bigint NOT NULL,
    kind        text NOT NULL,
    note        text NOT NULL DEFAULT '',
    document_id uuid,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    CHECK (kind IN ('opening', 'adjustment', 'sale', 'sale_return', 'purchase', 'purchase_return')),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON stock_moves (business_id, item_id) INCLUDE (qty);
CREATE INDEX ON stock_moves (business_id, at);

-- A customer's balance is what they owe the shop. A supplier's balance is what the
-- shop owes them. Each is the sum of amount.
CREATE TABLE party_entries (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    party_id    uuid NOT NULL,
    amount      bigint NOT NULL,
    kind        text NOT NULL
        CHECK (kind IN ('opening', 'document', 'payment', 'reversal')),
    note        text NOT NULL DEFAULT '',
    document_id uuid,
    reverses    uuid UNIQUE REFERENCES party_entries (id),
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON party_entries (business_id, party_id) INCLUDE (amount);

-- Money in is positive and money out is negative.
CREATE TABLE money_entries (
    seq         bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    method      text NOT NULL CHECK (method IN ('cash', 'upi', 'card', 'bank')),
    amount      bigint NOT NULL,
    kind        text NOT NULL CHECK (kind IN
        ('sale', 'refund', 'purchase', 'customer_payment', 'supplier_payment', 'expense', 'reversal')),
    category    text NOT NULL DEFAULT '',
    note        text NOT NULL DEFAULT '',
    document_id uuid,
    party_entry_id uuid,
    reverses    uuid UNIQUE REFERENCES money_entries (id),
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, party_entry_id) REFERENCES party_entries (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON money_entries (business_id, at);
CREATE INDEX ON money_entries (business_id, document_id) WHERE document_id IS NOT NULL;

CREATE TABLE cash_closings (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    last_seq    bigint NOT NULL,     -- the last money entry this closing counted
    expected    bigint NOT NULL,
    counted     bigint NOT NULL CHECK (counted >= 0),
    kept        bigint NOT NULL CHECK (kept BETWEEN 0 AND counted),  -- left in the drawer
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON cash_closings (business_id, store_id, at);

CREATE FUNCTION refuse_ledger_change() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN RAISE EXCEPTION '% cannot be edited', TG_TABLE_NAME; END $$;

GRANT SELECT, INSERT, UPDATE ON number_series TO retailerswish_app;
GRANT SELECT, INSERT, UPDATE (name, barcode, unit, hsn, gst_bp, price, mrp, cost, low_stock, active)
    ON items TO retailerswish_app;
GRANT SELECT, INSERT, UPDATE (name, phone, gstin, address, active) ON parties TO retailerswish_app;
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in [*EDITED, *LEDGERS, "number_series"]:
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
    for table in EDITED:
        run(
            f"CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION log_change()"
        )
    for table in LEDGERS:
        run(f"GRANT SELECT, INSERT ON {table} TO retailerswish_app")
        run(
            f"CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()"
        )
