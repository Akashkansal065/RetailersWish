"""Kits and recipes, freight in the cost, goods before their bill, requests between stores, cashier
shifts, goods held for orders, coupons, more barcodes, bank rules, equipment and statements."""

from alembic import op

revision = "kits"
down_revision = "deposits"

LEDGERS = [
    "productions", "purchase_charges", "receipts", "receipt_lines", "receipt_ends", "stock_requests",
    "stock_request_lines", "stock_request_ends", "shifts", "shift_ends", "asset_steps", "statement_links",
]
EDITED = ["recipes", "item_barcodes", "bank_rules", "assets"]
ONE_STORE = ["productions", "receipts", "shifts"]

SCHEMA = r"""
-- ---- Kits and recipes ----
-- A kit has no stock of its own: selling it takes its parts. Other recipes say what goes into
-- something the shop makes beforehand, which then has stock like any item.
CREATE TABLE recipes (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    item_id     uuid NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('kit', 'made')),
    makes       bigint NOT NULL DEFAULT 1000 CHECK (makes > 0),
    lines       jsonb NOT NULL,  -- [{item_id, qty}] for that many
    active      boolean NOT NULL DEFAULT true,
    CHECK (kind = 'made' OR makes = 1000),
    UNIQUE (business_id, item_id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
GRANT SELECT, INSERT, UPDATE (kind, makes, lines, active) ON recipes TO retailerswish_app;
CREATE TABLE productions (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    item_id     uuid NOT NULL,
    qty         bigint NOT NULL CHECK (qty > 0),
    lines       jsonb NOT NULL,  -- [{item_id, name, unit, qty}] that were used up
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON productions (business_id, at);

-- ---- Freight and the like that came on a later bill, added to what the goods cost ----
CREATE TABLE purchase_charges (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    document_id uuid NOT NULL,
    name        text NOT NULL,
    amount      bigint NOT NULL CHECK (amount > 0),
    by_what     text NOT NULL CHECK (by_what IN ('value', 'qty')),
    shares      jsonb NOT NULL,   -- {item_id: [amount, quantity]}, so that goods that go back take theirs along
    in_stock    bigint NOT NULL,  -- the part that went into stock. The rest was for goods already sold.
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON purchase_charges (business_id, document_id);

-- ---- Goods that came before the supplier's bill ----
CREATE TABLE receipts (
    id           uuid PRIMARY KEY,
    business_id  uuid NOT NULL,
    store_id     uuid NOT NULL,
    number       text NOT NULL,
    supplier_id  uuid NOT NULL,
    challan      text NOT NULL DEFAULT '',  -- the number on the supplier's delivery paper
    order_id     uuid,
    note         text NOT NULL DEFAULT '',
    user_id      uuid NOT NULL,
    at           timestamptz NOT NULL DEFAULT now(),
    request_hash bytea NOT NULL,
    UNIQUE (business_id, id),
    UNIQUE (business_id, number),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, supplier_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, order_id) REFERENCES purchase_orders (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON receipts (business_id, at);
CREATE INDEX ON receipts (business_id, order_id) WHERE order_id IS NOT NULL;
CREATE TABLE receipt_lines (
    business_id uuid NOT NULL,
    receipt_id  uuid NOT NULL,
    line        integer NOT NULL,
    item_id     uuid NOT NULL,
    name        text NOT NULL,
    unit        text NOT NULL,
    qty         bigint NOT NULL CHECK (qty > 0),
    cost        bigint,  -- expected cost of one, until the bill says what it is
    batch_id    uuid,
    PRIMARY KEY (receipt_id, line),
    FOREIGN KEY (business_id, receipt_id) REFERENCES receipts (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id),
    FOREIGN KEY (business_id, batch_id) REFERENCES batches (business_id, id)
);
CREATE TABLE receipt_ends (
    receipt_id  uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    document_id uuid,  -- the supplier's bill, or empty when the goods went back
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, receipt_id) REFERENCES receipts (business_id, id),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);

-- "cost" moves no goods. It only changes what the stock is worth.
ALTER TABLE stock_moves
    DROP CONSTRAINT stock_moves_kind_check,
    ADD CONSTRAINT stock_moves_kind_check CHECK (kind IN ('opening', 'adjustment', 'sale', 'sale_return',
        'purchase', 'purchase_return', 'transfer_out', 'transfer_in', 'repack', 'made', 'receipt',
        'receipt_end', 'cost')),
    ADD COLUMN receipt_id uuid,
    ADD FOREIGN KEY (business_id, receipt_id) REFERENCES receipts (business_id, id);
CREATE INDEX ON stock_moves (business_id, receipt_id) WHERE receipt_id IS NOT NULL;

-- ---- A store asks another for goods ----
CREATE TABLE stock_requests (
    id           uuid PRIMARY KEY,
    business_id  uuid NOT NULL,
    number       text NOT NULL,
    from_store   uuid NOT NULL,  -- which should send
    to_store     uuid NOT NULL,  -- which asks
    needed       date,
    note         text NOT NULL DEFAULT '',
    user_id      uuid NOT NULL,
    at           timestamptz NOT NULL DEFAULT now(),
    request_hash bytea NOT NULL,
    CHECK (from_store <> to_store),
    UNIQUE (business_id, id),
    UNIQUE (business_id, number),
    FOREIGN KEY (business_id, from_store) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, to_store) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON stock_requests (business_id, at);
CREATE TABLE stock_request_lines (
    business_id uuid NOT NULL,
    request_id  uuid NOT NULL,
    line        integer NOT NULL,
    item_id     uuid NOT NULL,
    name        text NOT NULL,
    unit        text NOT NULL,
    qty         bigint NOT NULL CHECK (qty > 0),
    PRIMARY KEY (request_id, line),
    FOREIGN KEY (business_id, request_id) REFERENCES stock_requests (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
CREATE TABLE stock_request_ends (
    request_id  uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, request_id) REFERENCES stock_requests (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
ALTER TABLE transfers ADD COLUMN request_id uuid,
    ADD FOREIGN KEY (business_id, request_id) REFERENCES stock_requests (business_id, id);
CREATE INDEX ON transfers (business_id, request_id) WHERE request_id IS NOT NULL;

-- ---- What one cashier took between two moments ----
CREATE TABLE shifts (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    store_id    uuid NOT NULL,
    user_id     uuid NOT NULL,
    opening     bigint NOT NULL CHECK (opening >= 0),  -- cash that the cashier was given
    at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON shifts (business_id, user_id, at);
CREATE TABLE shift_ends (
    shift_id    uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    cash        bigint NOT NULL CHECK (cash >= 0),
    upi         bigint NOT NULL CHECK (upi >= 0),
    card        bigint NOT NULL CHECK (card >= 0),
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, shift_id) REFERENCES shifts (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);

-- ---- Goods kept for the customer until the order is billed or closed ----
ALTER TABLE sale_orders ADD COLUMN hold boolean NOT NULL DEFAULT false;

-- ---- Ordering in time ----
ALTER TABLE items
    ADD COLUMN lead_days integer CHECK (lead_days BETWEEN 0 AND 365),        -- from order to delivery
    ADD COLUMN order_min bigint NOT NULL DEFAULT 0 CHECK (order_min >= 0);  -- the least a supplier sends
GRANT UPDATE (lead_days, order_min) ON items TO retailerswish_app;

-- ---- Offers that need a code ----
ALTER TABLE offers
    ADD COLUMN code text NOT NULL DEFAULT '' CHECK (code = upper(code)),
    ADD COLUMN max_uses integer CHECK (max_uses > 0);
CREATE UNIQUE INDEX ON offers (business_id, code) WHERE code <> '' AND active;

-- ---- Other barcodes of an item, such as the one on a case of 12 ----
CREATE TABLE item_barcodes (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    item_id     uuid NOT NULL,
    code        text NOT NULL CHECK (code <> ''),
    qty         bigint NOT NULL DEFAULT 1000 CHECK (qty > 0),
    UNIQUE (business_id, code),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
CREATE INDEX ON item_barcodes (business_id, item_id);
GRANT SELECT, INSERT, DELETE ON item_barcodes TO retailerswish_app;

-- ---- What a line of the bank statement is, by the words in it ----
CREATE TABLE bank_rules (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    words       text NOT NULL CHECK (words <> ''),
    money_in    boolean NOT NULL,
    account     text NOT NULL,
    note        text NOT NULL DEFAULT ''
);
GRANT SELECT, INSERT, DELETE ON bank_rules TO retailerswish_app;

-- ---- Equipment that loses value ----
CREATE TABLE assets (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    bought      date NOT NULL,
    cost        bigint NOT NULL CHECK (cost > 0),
    lost_before bigint NOT NULL DEFAULT 0 CHECK (lost_before >= 0),  -- before this software
    scrap       bigint NOT NULL DEFAULT 0 CHECK (scrap >= 0),        -- what it is worth in the end
    method      text NOT NULL CHECK (method IN ('line', 'falling')),
    months      integer CHECK (months BETWEEN 1 AND 600),            -- for "line"
    rate_bp     integer CHECK (rate_bp BETWEEN 1 AND 10000),         -- for "falling", in a year
    starts      date NOT NULL CHECK (extract(day FROM starts) = 1),  -- the first month that counts
    ended       date,
    removed     boolean NOT NULL DEFAULT false,  -- entered by mistake
    CHECK (scrap + lost_before <= cost),
    CHECK ((method = 'line') = (months IS NOT NULL) AND (method = 'falling') = (rate_bp IS NOT NULL)),
    UNIQUE (business_id, id)
);
GRANT SELECT, INSERT, UPDATE (name, ended, removed) ON assets TO retailerswish_app;
CREATE TABLE asset_steps (
    asset_id    uuid NOT NULL,
    business_id uuid NOT NULL,
    month       date NOT NULL,
    amount      bigint NOT NULL CHECK (amount > 0),
    journal_id  uuid NOT NULL,
    PRIMARY KEY (asset_id, month),
    FOREIGN KEY (business_id, asset_id) REFERENCES assets (business_id, id),
    FOREIGN KEY (business_id, journal_id) REFERENCES journals (business_id, id)
);

-- ---- A customer's account, for whoever has the token ----
CREATE TABLE statement_links (
    party_id    uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    token       text NOT NULL UNIQUE,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id)
);
CREATE FUNCTION find_statement_link(p_token text) RETURNS TABLE (business_id uuid, party_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT l.business_id, l.party_id FROM statement_links l JOIN parties p ON p.id = l.party_id
    WHERE l.token = p_token AND l.at > now() - interval '1 year' AND p.active AND p.erased_at IS NULL
$$;
REVOKE EXECUTE ON FUNCTION find_statement_link FROM PUBLIC;
GRANT EXECUTE ON FUNCTION find_statement_link TO retailerswish_app;
ALTER TABLE businesses ADD COLUMN wa_statement text NOT NULL DEFAULT '';
GRANT UPDATE (wa_statement) ON businesses TO retailerswish_app;
ALTER TABLE sent_messages
    DROP CONSTRAINT sent_messages_kind_check,
    ADD CONSTRAINT sent_messages_kind_check CHECK (kind IN ('bill', 'due', 'refill', 'summary', 'statement'));
"""

# Goods without a bill are the shop's, and so is the debt, until the bill or the goods going back.
POSTINGS = """
UNION ALL
SELECT r.business_id, r.id::text || x.part, 'receipt', x.at, y.account, x.sign * y.sign * v.value,
       NULL::uuid, r.id, r.number, 'Goods without a bill'
FROM receipts r LEFT JOIN receipt_ends e ON e.receipt_id = r.id
JOIN LATERAL (SELECT sum(round(l.qty * coalesce(l.cost, 0) / 1000.0))::bigint AS value
    FROM receipt_lines l WHERE l.receipt_id = r.id) v ON v.value <> 0
CROSS JOIN LATERAL (VALUES ('', 1, r.at), (':x', -1, e.at)) x (part, sign, at)
CROSS JOIN LATERAL (VALUES ('purchases', 1), ('unbilled', -1)) y (account, sign)
WHERE x.at IS NOT NULL
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in [*LEDGERS, *EDITED]:
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
    for table in LEDGERS:
        run(f"GRANT SELECT, INSERT ON {table} TO retailerswish_app")
        run(
            f"CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()"
        )
    for table in EDITED:
        run(
            f"CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION log_change()"
        )
    for table in ONE_STORE:
        run(
            f"CREATE POLICY own_store ON {table} AS RESTRICTIVE "
            "USING (current_store() IS NULL OR store_id = current_store())"
        )
    run(
        "CREATE POLICY own_store ON stock_requests AS RESTRICTIVE "
        "USING (current_store() IS NULL OR current_store() IN (from_store, to_store))"
    )
    now = run("SELECT pg_get_viewdef('postings'::regclass)").fetchone()[0].rstrip().rstrip(";")
    run(f"CREATE OR REPLACE VIEW postings WITH (security_invoker = true) AS {now} {POSTINGS}")
