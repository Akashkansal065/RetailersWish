"""Add-ons: what a shop can buy on top of its plan, such as e-invoices or room for more people."""

from alembic import op

revision = "addons"
down_revision = "0014"

SCHEMA = r"""
-- An add-on opens tabs that a plan leaves out, or makes room for more people and stores.
CREATE TABLE addons (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    about       text NOT NULL DEFAULT '',
    price_month bigint CHECK (price_month >= 100),  -- in paise with GST, for one of them
    price_year  bigint CHECK (price_year >= 100),   -- without any price, only we can give it
    tabs        text[] NOT NULL DEFAULT '{}',       -- as "feature.tab"
    users       int NOT NULL DEFAULT 0 CHECK (users >= 0),
    stores      int NOT NULL DEFAULT 0 CHECK (stores >= 0),
    on_sale     boolean NOT NULL DEFAULT true,
    position    int NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (cardinality(tabs) > 0 OR users + stores > 0)
);
CREATE UNIQUE INDEX ON addons (lower(name));

-- What a shop has. All of it ends together with the subscription.
CREATE TABLE subscription_addons (
    id          uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses (id),
    addon_id    uuid NOT NULL REFERENCES addons (id),
    paid        int NOT NULL DEFAULT 0 CHECK (paid >= 0),
    given       int NOT NULL DEFAULT 0 CHECK (given >= 0),  -- free, from us. Renewing keeps these.
    PRIMARY KEY (business_id, addon_id),
    CHECK (paid + given > 0)
);
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON subscription_addons
    FOR EACH ROW EXECUTE FUNCTION log_change();

-- A payment is for months of a plan with add-ons, or for more add-ons until the present last day.
ALTER TABLE plan_payments
    ALTER COLUMN months DROP NOT NULL,
    ADD COLUMN addons jsonb NOT NULL DEFAULT '[]',  -- [{id, name, quantity}]
    ADD COLUMN covers_until date,
    ADD CHECK ((months IS NULL) = (covers_until IS NOT NULL));

ALTER TABLE subscription_addons ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON subscription_addons USING (business_id = current_business());
CREATE POLICY panel ON subscription_addons TO retailerswish_panel USING (true);
GRANT SELECT ON addons TO retailerswish_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON addons TO retailerswish_panel;
GRANT SELECT, INSERT, UPDATE, DELETE ON subscription_addons TO retailerswish_app, retailerswish_panel;

-- What a shop may use: its plan and its add-ons together.
CREATE VIEW subscription_rights WITH (security_invoker = true) AS
SELECT s.business_id,
    ARRAY(SELECT tab FROM unnest(p.left_out) tab WHERE NOT EXISTS (
        SELECT FROM subscription_addons h JOIN addons a ON a.id = h.addon_id
        WHERE h.business_id = s.business_id AND tab = ANY (a.tabs))) AS left_out,
    p.max_users + coalesce(more.users, 0) AS max_users,
    p.max_stores + coalesce(more.stores, 0) AS max_stores
FROM subscriptions s JOIN plans p ON p.id = s.plan_id
CROSS JOIN LATERAL (
    SELECT sum(a.users * (h.paid + h.given))::int AS users, sum(a.stores * (h.paid + h.given))::int AS stores
    FROM subscription_addons h JOIN addons a ON a.id = h.addon_id WHERE h.business_id = s.business_id
) more;
GRANT SELECT ON subscription_rights TO retailerswish_app, retailerswish_panel;

-- E-way bills had one tab together with e-invoices. Everyone keeps what they had.
UPDATE plans SET left_out = left_out || '{billing.ewaybills}' WHERE 'billing.einvoices' = ANY (left_out);
ALTER TABLE roles DISABLE TRIGGER log_change;
UPDATE roles SET permissions = permissions || ARRAY(
    SELECT replace(one, 'einvoices', 'ewaybills') FROM unnest(permissions) one WHERE one LIKE 'billing.einvoices.%');
ALTER TABLE roles ENABLE TRIGGER log_change;

-- To start with. Shops see these once the team has given them prices.
INSERT INTO addons (name, about, tabs, users, stores, position) VALUES
    ('GST reports', 'GST summary and the GSTR-1 file', '{reports.gst}', 0, 0, 1),
    ('E-way bills', 'Files for the e-way bill portal', '{billing.ewaybills}', 0, 0, 2),
    ('E-invoices', 'Files for the e-invoice portal', '{billing.einvoices}', 0, 0, 3),
    ('Extra person', 'One more person who can sign in', '{}', 1, 0, 4),
    ('Extra store', 'One more shop for the same owner', '{}', 0, 1, 5);
INSERT INTO plans (name, about, max_users, max_stores, left_out) VALUES
    ('Basic', 'One shop with up to 3 people. Add more when you need it.', 3, 1,
     '{reports.gst,billing.ewaybills,billing.einvoices}')
    ON CONFLICT DO NOTHING;
"""


def upgrade():
    op.get_bind().connection.driver_connection.execute(SCHEMA)
