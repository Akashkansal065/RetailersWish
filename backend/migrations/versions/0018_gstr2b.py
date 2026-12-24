"""What suppliers reported to the GST portal (GSTR-2B), to match with the supplier bills."""

from alembic import op

revision = "gst_match"
down_revision = "books"

LEDGERS = ["gst_files", "gst_file_rows", "gst_choices"]

SCHEMA = r"""
-- A new file replaces the earlier ones of its month, unless it adds to them. The portal
-- splits a long list over several files.
CREATE TABLE gst_files (
    seq         bigint GENERATED ALWAYS AS IDENTITY,
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses (id),
    month       date NOT NULL,
    adds        boolean NOT NULL DEFAULT false,
    made_on     text NOT NULL DEFAULT '',  -- by the portal, as written there
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON gst_files (business_id, month, seq);

CREATE TABLE gst_file_rows (
    business_id uuid NOT NULL,
    file_id     uuid NOT NULL,
    row         integer NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('bill', 'credit', 'debit')),
    gstin       text NOT NULL,
    supplier    text NOT NULL DEFAULT '',
    number      text NOT NULL,
    day         date NOT NULL,
    replaces    text,                      -- the number that this amended document had before
    taxable     bigint NOT NULL,
    cgst        bigint NOT NULL,
    sgst        bigint NOT NULL,
    igst        bigint NOT NULL,
    cess        bigint NOT NULL,
    total       bigint NOT NULL,
    claimable   boolean NOT NULL,          -- the portal says that its tax can be claimed
    reason      text NOT NULL DEFAULT '',  -- why it cannot
    reverse     boolean NOT NULL,          -- the buyer pays the tax
    PRIMARY KEY (file_id, row),
    FOREIGN KEY (business_id, file_id) REFERENCES gst_files (business_id, id)
);

-- What the shop decided about a document on the portal. The newest one counts.
CREATE TABLE gst_choices (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    key         text NOT NULL,  -- supplier, kind, year and number, the same in every file
    choice      text NOT NULL CHECK (choice IN ('open', 'accept', 'wait', 'reject')),
    document_id uuid,           -- the shop's own bill, when a person matched the two
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON gst_choices (business_id, key, seq);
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
