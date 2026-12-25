"""Orders from a customer's account link, two shops that both use this app, what suppliers call
the items, and a code from the phone at sign-in."""

from alembic import op

revision = "linked_shops"
down_revision = "gst_portal"

SCHEMA = r"""
ALTER TABLE businesses ADD COLUMN link_orders boolean NOT NULL DEFAULT false;
GRANT UPDATE (link_orders) ON businesses TO retailerswish_app;

-- Known customers order here as well, from their account link or from their own shop in this app.
ALTER TABLE online_orders
    ADD COLUMN party_id  uuid,
    ADD COLUMN party_ref text NOT NULL DEFAULT '',   -- the number of the order in their own shop
    ADD FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id);

-- A supplier who uses this app too. The token opens the account that the supplier keeps for this shop.
CREATE TABLE supplier_links (
    party_id    uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    token       text NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id)
);
CREATE INDEX ON supplier_links (token);
GRANT SELECT, INSERT, DELETE ON supplier_links TO retailerswish_app;

-- What a supplier's bills call an item, learned when a person chose the item for a line.
CREATE TABLE supplier_items (
    business_id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    called      text NOT NULL,      -- letters and digits only
    item_id     uuid NOT NULL,
    their_item  uuid,               -- the item in the supplier's own shop
    PRIMARY KEY (supplier_id, called),
    FOREIGN KEY (business_id, supplier_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
GRANT SELECT, INSERT, UPDATE (item_id, their_item) ON supplier_items TO retailerswish_app;

-- A link that a connected shop uses does not stop after a year.
CREATE OR REPLACE FUNCTION find_statement_link(p_token text) RETURNS TABLE (business_id uuid, party_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT l.business_id, l.party_id FROM statement_links l JOIN parties p ON p.id = l.party_id
    JOIN subscriptions s ON s.business_id = l.business_id
    WHERE l.token = p_token AND p.active AND p.erased_at IS NULL AND s.state = 'active'
      AND (l.at > now() - interval '1 year' OR EXISTS (SELECT FROM supplier_links c WHERE c.token = l.token))
$$;

-- The code from an authenticator app, asked after the password. The change history leaves it out.
CREATE TABLE two_steps (
    user_id     uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    secret      bytea NOT NULL,           -- encrypted by app/vault.py
    step        bigint NOT NULL,          -- the last code that was used
    spare       bytea[] NOT NULL,         -- for a lost phone: each works once
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
GRANT SELECT, INSERT, UPDATE (step, spare), DELETE ON two_steps TO retailerswish_app;
GRANT SELECT (user_id), DELETE ON two_steps TO retailerswish_panel;
CREATE POLICY panel ON two_steps TO retailerswish_panel USING (true);
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in ("supplier_links", "supplier_items", "two_steps"):
        run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
