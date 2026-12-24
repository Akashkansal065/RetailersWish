"""Plans, subscriptions, sign-up, sign-in records, support requests, and the service's own panel.

The panel is a separate web server with its own database role, retailerswish_panel. It
sees the shops, their people and their subscriptions, but it has no rights at all on
items, bills, customers or money. The shops' web server still sees only one shop.
"""

from alembic import op

revision = "subscriptions"
down_revision = "0011"

SCHEMA = r"""
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'retailerswish_panel') THEN
        CREATE ROLE retailerswish_panel NOLOGIN;
    END IF;
END $$;
GRANT USAGE ON SCHEMA public TO retailerswish_panel;

-- ---- The service's own people. The shops' web server has no rights on these. ----

CREATE TABLE panel_roles (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    is_owner    boolean NOT NULL DEFAULT false,
    permissions text[] NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ON panel_roles (lower(name));
CREATE UNIQUE INDEX ON panel_roles (is_owner) WHERE is_owner;
CREATE TABLE panel_users (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    username      text NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9._-]{2,40}$'),
    name          text NOT NULL,
    role_id       uuid NOT NULL REFERENCES panel_roles (id),
    active        boolean NOT NULL DEFAULT true,
    password_hash text NOT NULL,
    totp          bytea,                       -- encrypted. Empty until an authenticator app is set up.
    totp_step     bigint NOT NULL DEFAULT 0,   -- the last code used, so that none works twice
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE panel_sessions (
    token_hash bytea PRIMARY KEY,
    user_id    uuid NOT NULL REFERENCES panel_users (id),
    ip         text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_seen  timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);
-- What the team did. shop is not a foreign key, so that nothing can hold it back.
CREATE TABLE panel_log (
    id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at      timestamptz NOT NULL DEFAULT now(),
    user_id uuid NOT NULL REFERENCES panel_users (id),
    action  text NOT NULL,
    shop    uuid,
    details jsonb NOT NULL DEFAULT '{}',
    ip      text NOT NULL
);
CREATE INDEX ON panel_log (shop, id);
CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON panel_log
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change();

-- ---- Plans and settings of the service ----

CREATE TABLE plans (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    about       text NOT NULL DEFAULT '',
    price_month bigint CHECK (price_month >= 100),  -- in paise with GST. Empty: cannot be bought so.
    price_year  bigint CHECK (price_year >= 100),
    max_users   int CHECK (max_users > 0),          -- empty means no limit
    max_stores  int CHECK (max_stores > 0),
    -- Tabs that the plan does not have, as "feature.tab". New tabs are therefore in
    -- every plan until someone takes them out.
    left_out    text[] NOT NULL DEFAULT '{}',
    on_sale     boolean NOT NULL DEFAULT true,
    position    int NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ON plans (lower(name));
INSERT INTO plans (name, about) VALUES ('Complete', 'Every feature, without limits');

CREATE TABLE service_settings (
    only_row       boolean PRIMARY KEY DEFAULT true CHECK (only_row),
    sign_up        text NOT NULL DEFAULT 'open' CHECK (sign_up IN ('open', 'approval', 'closed')),
    trial_days     int NOT NULL DEFAULT 14 CHECK (trial_days BETWEEN 1 AND 365),
    trial_plan_id  uuid NOT NULL REFERENCES plans (id),
    grace_days     int NOT NULL DEFAULT 7 CHECK (grace_days BETWEEN 0 AND 90),
    support_phone  text NOT NULL DEFAULT '',
    support_email  text NOT NULL DEFAULT '',
    seller_name    text NOT NULL DEFAULT 'RetailersWish',
    seller_address text NOT NULL DEFAULT '',
    seller_gstin   text,
    gst_bp         int NOT NULL DEFAULT 1800 CHECK (gst_bp BETWEEN 0 AND 10000),
    invoice_prefix text NOT NULL DEFAULT 'RW' CHECK (invoice_prefix ~ '^[A-Z0-9]{1,4}$')
);
INSERT INTO service_settings (trial_plan_id) SELECT id FROM plans;

-- Encrypted by app/vault.py with SECRETS_KEY, which is never in the database.
CREATE TABLE service_keys (
    name       text PRIMARY KEY,
    value      bytea NOT NULL,
    hint       text NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now(),
    changed_by uuid REFERENCES panel_users (id)
);
CREATE TABLE invoice_numbers (year text PRIMARY KEY, last int NOT NULL);
CREATE TABLE announcements (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    text       text NOT NULL,
    starts_at  timestamptz NOT NULL,
    ends_at    timestamptz NOT NULL CHECK (ends_at > starts_at),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- ---- Each shop's subscription ----

CREATE TABLE subscriptions (
    id            uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    business_id   uuid PRIMARY KEY REFERENCES businesses (id),
    plan_id       uuid NOT NULL REFERENCES plans (id),
    state         text NOT NULL DEFAULT 'active' CHECK (state IN ('waiting', 'active', 'blocked', 'closed')),
    reason        text NOT NULL DEFAULT '',   -- why it is blocked. The shop sees this.
    trial         boolean NOT NULL DEFAULT false,
    ends_on       date,                       -- the last day. Empty means that it never ends.
    contact_phone text NOT NULL DEFAULT '',
    contact_email text NOT NULL DEFAULT ''
);
CREATE TABLE plan_payments (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    plan_id     uuid NOT NULL REFERENCES plans (id),
    months      int NOT NULL CHECK (months BETWEEN 1 AND 60),
    amount      bigint NOT NULL CHECK (amount > 0),
    method      text NOT NULL CHECK (method IN ('razorpay', 'upi', 'bank', 'cash', 'card', 'other')),
    state       text NOT NULL DEFAULT 'started' CHECK (state IN ('started', 'paid', 'given up')),
    link_id     text UNIQUE,                  -- Razorpay's payment link
    link        text NOT NULL DEFAULT '',
    reference   text NOT NULL DEFAULT '',     -- Razorpay's payment, or what the team wrote down
    at          timestamptz NOT NULL DEFAULT now(),
    paid_at     timestamptz,
    ends_on     date,                         -- the new last day that this payment gave
    number      text UNIQUE,
    invoice     jsonb,                        -- what the invoice says, fixed on the day it was made
    CHECK ((state = 'paid') = (number IS NOT NULL AND invoice IS NOT NULL AND paid_at IS NOT NULL)),
    UNIQUE (business_id, id)
);
CREATE INDEX ON plan_payments (business_id, at);
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON subscriptions
    FOR EACH ROW EXECUTE FUNCTION log_change();
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON plan_payments
    FOR EACH ROW EXECUTE FUNCTION log_change();

-- Every shop has a subscription from its first moment. Without other wishes it never ends.
CREATE FUNCTION start_subscription() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$ BEGIN
    INSERT INTO subscriptions (business_id, plan_id) SELECT NEW.id, trial_plan_id FROM service_settings;
    RETURN NULL;
END $$;
CREATE TRIGGER start_subscription AFTER INSERT ON businesses
    FOR EACH ROW EXECUTE FUNCTION start_subscription();
INSERT INTO subscriptions (business_id, plan_id) SELECT b.id, s.trial_plan_id FROM businesses b, service_settings s;

-- After the last day come some days of grace, and then the shop can only look.
CREATE FUNCTION subscription_over(p_ends_on date) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT coalesce(p_ends_on + grace_days < (now() AT TIME ZONE 'Asia/Kolkata')::date, false)
    FROM service_settings
$$;

-- ---- People ----

ALTER TABLE users
    ADD COLUMN blocked_reason text,           -- set only by the service. The shop cannot undo it.
    ADD COLUMN removed_at timestamptz,        -- hidden, but bills and history still name them
    ADD COLUMN new_password_due boolean NOT NULL DEFAULT false;
GRANT UPDATE (removed_at, username, new_password_due) ON users TO retailerswish_app;
REVOKE INSERT ON users FROM retailerswish_app;
GRANT INSERT (business_id, username, name, role_id, store_id, password_hash) ON users TO retailerswish_app;

ALTER TABLE sessions
    ADD COLUMN id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    ADD COLUMN last_seen timestamptz NOT NULL DEFAULT now(),
    ADD COLUMN ip text NOT NULL DEFAULT '',
    ADD COLUMN device text NOT NULL DEFAULT '';
GRANT UPDATE (last_seen) ON sessions TO retailerswish_app;

CREATE TABLE sign_ins (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    ok          boolean NOT NULL,
    ip          text NOT NULL,
    device      text NOT NULL,
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON sign_ins (business_id, id);
CREATE TABLE sign_ups (
    at    timestamptz NOT NULL DEFAULT now(),
    ip    text NOT NULL
);

-- ---- Problems: what went wrong by itself, and what people ask ----

CREATE TABLE error_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid REFERENCES businesses (id),
    user_id     uuid,
    at          timestamptz NOT NULL DEFAULT now(),
    source      text NOT NULL CHECK (source IN ('server', 'screen', 'panel')),
    kind        text NOT NULL,                -- the same for every repeat of one problem
    reference   text NOT NULL,                -- what the person saw on the screen
    place       text NOT NULL,
    message     text NOT NULL,
    details     text NOT NULL,
    solved_at   timestamptz
);
CREATE INDEX ON error_log (kind, id);
CREATE INDEX ON error_log (at);
-- The web server can add a problem and never read one back. A fault that repeats must not
-- fill the disk, so each shop has a limit, and old entries go.
CREATE FUNCTION report_error(p_business uuid, p_user uuid, p_source text, p_kind text,
    p_reference text, p_place text, p_message text, p_details text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$ BEGIN
    DELETE FROM error_log WHERE at < now() - interval '90 days';
    IF (SELECT count(*) FROM error_log WHERE at > now() - interval '1 hour'
        AND business_id IS NOT DISTINCT FROM p_business) < 100 THEN
        INSERT INTO error_log (business_id, user_id, source, kind, reference, place, message, details)
        VALUES (p_business, p_user, p_source, p_kind, p_reference, left(p_place, 300),
                left(p_message, 1000), left(p_details, 8000));
    END IF;
END $$;

CREATE TABLE tickets (
    id          uuid PRIMARY KEY,
    number      bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    business_id uuid NOT NULL REFERENCES businesses (id),
    user_id     uuid NOT NULL,
    subject     text NOT NULL,
    state       text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'answered', 'closed')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    changed_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON tickets (business_id, changed_at);
CREATE TABLE ticket_messages (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id   uuid NOT NULL,
    ticket_id     uuid NOT NULL,
    user_id       uuid,
    panel_user_id uuid REFERENCES panel_users (id),
    text          text NOT NULL,
    at            timestamptz NOT NULL DEFAULT now(),
    CHECK ((user_id IS NULL) <> (panel_user_id IS NULL)),
    FOREIGN KEY (business_id, ticket_id) REFERENCES tickets (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON ticket_messages (business_id, ticket_id);
-- What the team writes down about a shop. The shop never sees it.
CREATE TABLE shop_notes (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id   uuid NOT NULL REFERENCES businesses (id),
    panel_user_id uuid NOT NULL REFERENCES panel_users (id),
    text          text NOT NULL,
    at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON shop_notes (business_id, id);
CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON ticket_messages
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change();
CREATE TRIGGER keep_ledger BEFORE UPDATE OR DELETE OR TRUNCATE ON shop_notes
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change();

-- ---- Who may touch what ----

ALTER TABLE subscriptions   ENABLE ROW LEVEL SECURITY;
ALTER TABLE plan_payments   ENABLE ROW LEVEL SECURITY;
ALTER TABLE sign_ins        ENABLE ROW LEVEL SECURITY;
ALTER TABLE error_log       ENABLE ROW LEVEL SECURITY;
ALTER TABLE tickets         ENABLE ROW LEVEL SECURITY;
ALTER TABLE ticket_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE shop_notes      ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON subscriptions   USING (business_id = current_business());
CREATE POLICY own_business ON plan_payments   USING (business_id = current_business());
CREATE POLICY own_business ON tickets         USING (business_id = current_business());
CREATE POLICY own_business ON ticket_messages USING (business_id = current_business());
CREATE POLICY own_business ON sign_ins FOR SELECT USING (business_id = current_business());
CREATE POLICY own_business_add ON sign_ins FOR INSERT WITH CHECK (business_id = current_business());
CREATE POLICY own_business_old ON sign_ins FOR DELETE
    USING (business_id = current_business() AND at < now() - interval '180 days');

GRANT SELECT ON plans, service_settings, service_keys, announcements TO retailerswish_app;
GRANT SELECT, UPDATE (plan_id, trial, ends_on) ON subscriptions TO retailerswish_app;
GRANT SELECT, INSERT, UPDATE (state, link_id, link, reference, paid_at, ends_on, number, invoice)
    ON plan_payments TO retailerswish_app;
GRANT SELECT, INSERT, UPDATE ON invoice_numbers TO retailerswish_app, retailerswish_panel;
GRANT SELECT, INSERT, DELETE ON sign_ins, sign_ups TO retailerswish_app;
GRANT SELECT, INSERT (id, business_id, user_id, subject), UPDATE (state, changed_at) ON tickets TO retailerswish_app;
GRANT SELECT, INSERT (business_id, ticket_id, user_id, text) ON ticket_messages TO retailerswish_app;

GRANT SELECT, INSERT, UPDATE, DELETE ON panel_roles, panel_users, panel_sessions, plans,
    service_keys, announcements TO retailerswish_panel;
GRANT SELECT, INSERT ON panel_log, ticket_messages, shop_notes TO retailerswish_panel;
GRANT SELECT, UPDATE ON service_settings TO retailerswish_panel;
GRANT SELECT, INSERT, DELETE ON login_failures TO retailerswish_panel;
GRANT SELECT, UPDATE (name) ON businesses TO retailerswish_panel;
GRANT SELECT ON stores, roles, change_log, sign_ins TO retailerswish_panel;
GRANT SELECT, UPDATE (name, username, active, password_hash, blocked_reason, removed_at, new_password_due)
    ON users TO retailerswish_panel;
GRANT SELECT, DELETE ON sessions TO retailerswish_panel;
GRANT SELECT, UPDATE ON subscriptions TO retailerswish_panel;
GRANT SELECT, INSERT, UPDATE ON plan_payments TO retailerswish_panel;
GRANT SELECT, UPDATE (state, changed_at) ON tickets TO retailerswish_panel;
GRANT SELECT, UPDATE (solved_at) ON error_log TO retailerswish_panel;

-- ---- The only ways past row level security ----

CREATE FUNCTION open_shop(p_code text, p_name text, p_owner text, p_username text, p_password_hash text,
    p_roles jsonb) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE new_id uuid;
BEGIN
    INSERT INTO businesses (code, name) VALUES (p_code, p_name) RETURNING id INTO new_id;
    INSERT INTO stores (business_id, name) VALUES (new_id, p_name);
    INSERT INTO roles (business_id, name, is_owner, permissions)
        SELECT new_id, 'Owner', true, '{}' UNION ALL
        SELECT new_id, key, false, ARRAY(SELECT jsonb_array_elements_text(value)) FROM jsonb_each(p_roles);
    INSERT INTO users (business_id, username, name, password_hash, role_id)
        SELECT new_id, p_username, p_owner, p_password_hash, id FROM roles WHERE business_id = new_id AND is_owner;
    RETURN new_id;
END $$;

-- What a shop that has just signed up starts with, by the service's settings.
CREATE FUNCTION start_trial(p_business uuid, p_phone text, p_email text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    UPDATE subscriptions s SET trial = true, contact_phone = p_phone, contact_email = p_email,
        state = CASE WHEN x.sign_up = 'approval' THEN 'waiting' ELSE 'active' END,
        ends_on = (now() AT TIME ZONE 'Asia/Kolkata')::date + x.trial_days - 1
    FROM service_settings x WHERE s.business_id = p_business AND NOT s.trial AND s.ends_on IS NULL
        AND EXISTS (SELECT FROM businesses b WHERE b.id = p_business AND b.created_at = now())
$$;

DROP FUNCTION find_login, find_session;
CREATE FUNCTION find_login(p_code text, p_username text)
RETURNS TABLE (user_id uuid, business_id uuid, password_hash text, state text, reason text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT u.id, u.business_id, u.password_hash,
           CASE WHEN s.state <> 'active' THEN s.state WHEN u.blocked_reason IS NOT NULL THEN 'person' ELSE 'active' END,
           CASE WHEN s.state <> 'active' THEN s.reason ELSE coalesce(u.blocked_reason, '') END
    FROM users u JOIN businesses b ON b.id = u.business_id JOIN subscriptions s ON s.business_id = b.id
    WHERE b.code = p_code AND u.username = p_username AND u.active
$$;
CREATE FUNCTION find_session(p_token_hash bytea)
RETURNS TABLE (user_id uuid, business_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT s.user_id, s.business_id
    FROM sessions s JOIN users u ON u.id = s.user_id JOIN subscriptions x ON x.business_id = s.business_id
    WHERE s.token_hash = p_token_hash AND s.expires_at > now() AND u.active
      AND u.blocked_reason IS NULL AND x.state = 'active'
$$;
CREATE OR REPLACE FUNCTION find_online_shop(p_code text) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT b.id FROM businesses b JOIN subscriptions s ON s.business_id = b.id
    WHERE b.code = p_code AND b.online <> 'off' AND s.state = 'active' AND NOT subscription_over(s.ends_on)
$$;
CREATE FUNCTION find_payment(p_link_id text) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT business_id FROM plan_payments WHERE link_id = p_link_id
$$;
-- How much a shop uses the service, and nothing about what it sells or to whom.
CREATE FUNCTION shop_usage() RETURNS TABLE (business_id uuid, users bigint, stores bigint, items bigint,
    bills bigint, recent_bills bigint, last_bill timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT b.id,
        (SELECT count(*) FROM users u WHERE u.business_id = b.id AND u.active),
        (SELECT count(*) FROM stores s WHERE s.business_id = b.id),
        (SELECT count(*) FROM items i WHERE i.business_id = b.id AND i.active),
        coalesce(d.bills, 0), coalesce(d.recent, 0), d.last
    FROM businesses b LEFT JOIN (
        SELECT documents.business_id, count(*) AS bills, max(at) AS last,
               count(*) FILTER (WHERE at > now() - interval '30 days') AS recent
        FROM documents WHERE kind = 'sale' GROUP BY 1) d ON d.business_id = b.id
$$;

REVOKE EXECUTE ON FUNCTION open_shop, start_trial, find_login, find_session, find_payment, shop_usage,
    report_error, start_subscription, subscription_over FROM PUBLIC;
GRANT EXECUTE ON FUNCTION open_shop, start_trial, find_login, find_session, find_payment TO retailerswish_app;
GRANT EXECUTE ON FUNCTION open_shop, start_trial, shop_usage TO retailerswish_panel;
GRANT EXECUTE ON FUNCTION report_error, subscription_over TO retailerswish_app, retailerswish_panel;
"""

PANEL_SEES = [
    "stores", "roles", "users", "sessions", "change_log", "subscriptions", "plan_payments",
    "sign_ins", "error_log", "tickets", "ticket_messages", "shop_notes", "businesses",
]


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    for table in PANEL_SEES:
        run(f"CREATE POLICY panel ON {table} TO retailerswish_panel USING (true)")
