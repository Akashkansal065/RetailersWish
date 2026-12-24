"""Links to bills, photos and payment on the online page, and the shop's own accounts with
Razorpay, WhatsApp and the GST e-invoice system."""

from alembic import op

revision = "connections"
down_revision = "services"

SCHEMA = r"""
-- Keys of the shop's own accounts, encrypted by app/vault.py like the service's own.
CREATE TABLE shop_keys (
    id          uuid NOT NULL DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    value       bytea NOT NULL,
    hint        text NOT NULL,
    changed_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (business_id, name)
);
ALTER TABLE shop_keys ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON shop_keys USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (value, hint, changed_at), DELETE ON shop_keys TO retailerswish_app;

-- Who changed which key, without the key.
CREATE FUNCTION log_key_change() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE one shop_keys := coalesce(NEW, OLD);
BEGIN
    IF forgetting() THEN RETURN NULL; END IF;
    INSERT INTO change_log (business_id, user_id, action, table_name, row_id, before, after) VALUES (
        one.business_id, acting_user(), lower(TG_OP), 'shop_keys', one.id,
        CASE WHEN TG_OP <> 'INSERT' THEN jsonb_build_object('name', OLD.name) END,
        CASE WHEN TG_OP <> 'DELETE' THEN jsonb_build_object('name', NEW.name, 'key', 'changed') END);
    RETURN NULL;
END $$;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON shop_keys
    FOR EACH ROW EXECUTE FUNCTION log_key_change();

ALTER TABLE businesses
    ADD COLUMN online_pay boolean NOT NULL DEFAULT false,
    -- Names of the message templates that WhatsApp approved. Empty sends nothing by itself.
    ADD COLUMN wa_language text NOT NULL DEFAULT 'en',
    ADD COLUMN wa_bill text NOT NULL DEFAULT '',
    ADD COLUMN wa_due text NOT NULL DEFAULT '',
    ADD COLUMN wa_due_days integer NOT NULL DEFAULT 7 CHECK (wa_due_days BETWEEN 2 AND 60),
    ADD COLUMN wa_refill text NOT NULL DEFAULT '';
GRANT UPDATE (online_pay, wa_language, wa_bill, wa_due, wa_due_days, wa_refill) ON businesses TO retailerswish_app;
ALTER TABLE users ADD COLUMN daily_summary boolean NOT NULL DEFAULT false;
GRANT UPDATE (daily_summary) ON users TO retailerswish_app;

-- Whoever has the token can see this one bill, without signing in.
CREATE TABLE bill_links (
    document_id uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    token       text NOT NULL UNIQUE,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id)
);
ALTER TABLE bill_links ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON bill_links USING (business_id = current_business());
GRANT SELECT, INSERT ON bill_links TO retailerswish_app;
CREATE FUNCTION find_bill_link(p_token text) RETURNS TABLE (business_id uuid, document_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT business_id, document_id FROM bill_links WHERE token = p_token AND at > now() - interval '1 year'
$$;
REVOKE EXECUTE ON FUNCTION find_bill_link FROM PUBLIC;
GRANT EXECUTE ON FUNCTION find_bill_link TO retailerswish_app;

-- shortcut: photos are in the database, so they are in every backup. Move them to file
-- storage when shops together have more than a few gigabytes.
CREATE TABLE item_photos (
    item_id     uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    type        text NOT NULL CHECK (type IN ('image/jpeg', 'image/webp', 'image/png')),
    data        bytea NOT NULL CHECK (length(data) <= 400000),
    changed_at  timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, item_id) REFERENCES items (business_id, id)
);
ALTER TABLE item_photos ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON item_photos USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (type, data, changed_at), DELETE ON item_photos TO retailerswish_app;

-- Money asked for through the shop's own Razorpay account.
CREATE TABLE payment_requests (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    kind        text NOT NULL CHECK (kind IN ('counter', 'online')),
    order_id    uuid,
    amount      bigint NOT NULL CHECK (amount > 0),
    link_id     text NOT NULL,
    link        text NOT NULL,
    paid_at     timestamptz,
    payment_id  text NOT NULL DEFAULT '',
    at          timestamptz NOT NULL DEFAULT now(),
    CHECK ((kind = 'online') = (order_id IS NOT NULL)),
    FOREIGN KEY (business_id, order_id) REFERENCES online_orders (business_id, id)
);
CREATE INDEX ON payment_requests (business_id, order_id);
ALTER TABLE payment_requests ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON payment_requests USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (paid_at, payment_id) ON payment_requests TO retailerswish_app;

CREATE TABLE online_steps (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    order_id    uuid NOT NULL,
    state       text NOT NULL CHECK (state IN ('packed', 'on_the_way', 'delivered')),
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, order_id) REFERENCES online_orders (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON online_steps (business_id, order_id, seq);

-- What was sent by itself, so that nobody gets it twice.
CREATE TABLE sent_messages (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    kind        text NOT NULL CHECK (kind IN ('bill', 'due', 'refill', 'summary')),
    subject     uuid NOT NULL,  -- the bill, the customer, or the user
    problem     text NOT NULL DEFAULT '',  -- why it did not go out
    at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON sent_messages (business_id, kind, subject, at);
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in ("online_steps", "sent_messages", "bill_links"):
        if table != "bill_links":  # It has these already.
            run(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            run(f"CREATE POLICY own_business ON {table} USING (business_id = current_business())")
            run(f"GRANT SELECT, INSERT ON {table} TO retailerswish_app")
        run(
            f"CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()"
        )
