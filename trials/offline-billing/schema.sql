-- One series per device that takes a counter. A replaced or wiped device gets a
-- new series, so it can never reuse a number that an older device printed.
CREATE TABLE IF NOT EXISTS series (
    code       text PRIMARY KEY,
    counter    text NOT NULL,
    device_id  uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (counter, device_id)
);

CREATE TABLE IF NOT EXISTS items (
    id          integer PRIMARY KEY,
    barcode     text NOT NULL UNIQUE,
    name        text NOT NULL,
    price_paise integer NOT NULL CHECK (price_paise >= 0)
);

CREATE TABLE IF NOT EXISTS bills (
    id             uuid PRIMARY KEY,
    number         text NOT NULL UNIQUE CHECK (length(number) <= 16),
    series         text NOT NULL REFERENCES series (code),
    financial_year text NOT NULL,
    seq            integer NOT NULL CHECK (seq > 0),
    billed_at      timestamptz NOT NULL,
    received_at    timestamptz NOT NULL DEFAULT now(),
    total_paise    bigint NOT NULL,
    lines          jsonb NOT NULL,
    UNIQUE (series, financial_year, seq)
);

-- Stock on hand is the sum of these rows. It may go below zero when two
-- offline counters sell the same last piece.
CREATE TABLE IF NOT EXISTS stock_moves (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id  integer NOT NULL REFERENCES items (id),
    quantity integer NOT NULL,
    bill_id  uuid REFERENCES bills (id)
);
