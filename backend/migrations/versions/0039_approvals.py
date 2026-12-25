"""Asking a second person for approval."""

from alembic import op

revision = "approvals"
down_revision = "linked_shops"

LEDGERS = ["approvals", "approval_steps"]

SCHEMA = r"""
-- From which size on an action needs the approval of a second person. NULL is never.
ALTER TABLE businesses
    ADD COLUMN return_limit bigint CHECK (return_limit >= 0),          -- paise of one return
    ADD COLUMN correction_limit bigint CHECK (correction_limit >= 0),  -- paise of stock taken off
    ADD COLUMN price_cut_limit integer CHECK (price_cut_limit BETWEEN 0 AND 100);  -- percent
GRANT UPDATE (return_limit, correction_limit, price_cut_limit) ON businesses TO retailerswish_app;

CREATE TABLE approvals (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    store_id    uuid,                -- NULL when it concerns every store, such as a price
    kind        text NOT NULL,
    fingerprint bytea NOT NULL,      -- of the exact action, so that it cannot be changed later
    amount      bigint NOT NULL,     -- the action may be smaller than this, but not larger
    covers      text[] NOT NULL DEFAULT '{}',  -- the marks that a bill does not get
    text        text NOT NULL,       -- written by the server, from the action itself
    note        text NOT NULL DEFAULT '',
    party_id    uuid,                -- the customer it names, so that it can be forgotten
    user_id     uuid NOT NULL,       -- who asks
    at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, store_id) REFERENCES stores (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON approvals (business_id, at);
CREATE INDEX ON approvals (party_id) WHERE party_id IS NOT NULL;

CREATE TABLE approval_steps (
    business_id uuid NOT NULL,
    approval_id uuid NOT NULL,
    step        text NOT NULL CHECK (step IN ('approved', 'refused', 'withdrawn', 'used')),
    note        text NOT NULL DEFAULT '',
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, approval_id) REFERENCES approvals (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
-- One answer, and one use.
CREATE UNIQUE INDEX ON approval_steps (approval_id, (step = 'used'));
CREATE INDEX ON money_entries (business_id, user_id, seq);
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
    run("CREATE POLICY own_store ON approvals AS RESTRICTIVE USING (current_store() IS NULL OR store_id = current_store())")
