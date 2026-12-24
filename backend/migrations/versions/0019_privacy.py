"""The Digital Personal Data Protection Act: notices, consent, people's requests, breaches,
who opened personal data, and forgetting what is no longer needed."""

from alembic import op

revision = "privacy"
down_revision = "gst_match"

LEDGERS = ["agreements", "consents", "refill_stops", "privacy_requests", "privacy_request_events", "access_log"]

SCHEMA = r"""
-- ---- Settings ----

ALTER TABLE businesses
    -- Who answers questions about personal data. Shown on the notice and on bills.
    ADD COLUMN privacy_name  text NOT NULL DEFAULT '',
    ADD COLUMN privacy_phone text NOT NULL DEFAULT '',
    ADD COLUMN privacy_email text NOT NULL DEFAULT '',
    -- In years. GST law asks for 72 months after the annual return is due, which is up to 7 years
    -- and 9 months after a bill. The Drugs Rules ask for 3 years for the Schedule H1 register.
    ADD COLUMN keep_bills integer NOT NULL DEFAULT 8 CHECK (keep_bills BETWEEN 8 AND 20),
    ADD COLUMN keep_rx integer NOT NULL DEFAULT 3 CHECK (keep_rx BETWEEN 3 AND 20),
    -- Customers who have not come for so long are forgotten. Empty means never by itself.
    ADD COLUMN keep_customers integer DEFAULT 3 CHECK (keep_customers BETWEEN 1 AND 20);
GRANT UPDATE (privacy_name, privacy_phone, privacy_email, keep_bills, keep_rx, keep_customers)
    ON businesses TO retailerswish_app;
ALTER TABLE service_settings
    ADD COLUMN privacy_name  text NOT NULL DEFAULT '',
    ADD COLUMN privacy_phone text NOT NULL DEFAULT '',
    ADD COLUMN privacy_email text NOT NULL DEFAULT '';

-- ---- Agreements and consent. The newest entry counts, and all stay as proof. ----

-- The shop's acceptance of the terms, under which RetailersWish handles its customers' data.
CREATE TABLE agreements (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses (id),
    person      text NOT NULL,
    version     text NOT NULL,
    ip          text NOT NULL,
    at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON agreements (business_id, at);
-- Whether a customer wants offers. Bills and dues need no consent.
CREATE TABLE consents (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    party_id    uuid NOT NULL,
    given       boolean NOT NULL,
    how         text NOT NULL CHECK (how IN ('in_person', 'phone', 'message', 'written', 'erased')),
    notice      text NOT NULL,  -- the version of the notice that they could read
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, party_id) REFERENCES parties (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON consents (business_id, party_id, seq);
ALTER TABLE prescriptions
    ADD COLUMN refill_ok boolean NOT NULL DEFAULT false,   -- the patient agreed to a reminder
    -- For a patient under 18: the parent or guardian who agreed, and how the shop knows them.
    ADD COLUMN guardian text NOT NULL DEFAULT '',
    ADD COLUMN guardian_proof text NOT NULL DEFAULT '';
-- No more refill reminders to this phone for the bills made until then.
CREATE TABLE refill_stops (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    phone       text NOT NULL CHECK (phone ~ '^[0-9]{10}$'),
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON refill_stops (business_id, phone);

-- The last ten digits, by which a person is found however the number was typed.
CREATE FUNCTION phone_key(p_phone text) RETURNS text LANGUAGE sql IMMUTABLE AS
$$ SELECT right(regexp_replace(p_phone, '\D', '', 'g'), 10) $$;

-- ---- What people ask about their data ----

CREATE TABLE privacy_requests (
    id          uuid PRIMARY KEY,
    number      bigint GENERATED ALWAYS AS IDENTITY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    kind        text NOT NULL CHECK (kind IN ('see', 'correct', 'erase', 'withdraw', 'nominate', 'complaint')),
    name        text NOT NULL,
    phone       text NOT NULL,
    email       text NOT NULL DEFAULT '',
    text        text NOT NULL DEFAULT '',
    user_id     uuid,           -- who wrote it down in the shop, or empty when it came from the page
    at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON privacy_requests (business_id, at);
CREATE TABLE privacy_request_events (
    seq         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    request_id  uuid NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('note', 'done', 'refused', 'reopened')),
    text        text NOT NULL,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (business_id, request_id) REFERENCES privacy_requests (business_id, id),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON privacy_request_events (business_id, request_id, seq);
ALTER TABLE tickets ADD COLUMN privacy boolean NOT NULL DEFAULT false;  -- about the person's own data
GRANT INSERT (privacy) ON tickets TO retailerswish_app;

-- ---- Breaches. Without a business it is the service's own, and each shop gets a copy. ----

CREATE TABLE breaches (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id     uuid REFERENCES businesses (id),
    source_id       uuid REFERENCES breaches (id),
    title           text NOT NULL,
    found_at        timestamptz NOT NULL,       -- the 72 hours run from here
    happened        text NOT NULL DEFAULT '',   -- when and where
    what            text NOT NULL DEFAULT '',   -- the nature of it, and which data
    extent          text NOT NULL DEFAULT '',   -- how many people and records
    consequences    text NOT NULL DEFAULT '',
    measures        text NOT NULL DEFAULT '',   -- to limit the harm
    advice          text NOT NULL DEFAULT '',   -- what people can do themselves
    cause           text NOT NULL DEFAULT '',   -- facts that led to it, and who caused it
    remedy          text NOT NULL DEFAULT '',   -- so that it does not happen again
    board_told_at   timestamptz,
    board_report_at timestamptz,
    people_told_at  timestamptz,
    people_told_how text NOT NULL DEFAULT '',
    closed_at       timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_id, business_id),
    CHECK (source_id IS NULL OR business_id IS NOT NULL)
);
CREATE INDEX ON breaches (business_id);
CREATE TRIGGER log_change AFTER INSERT OR UPDATE ON breaches
    FOR EACH ROW WHEN (NEW.business_id IS NOT NULL) EXECUTE FUNCTION log_change();
ALTER TABLE breaches ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON breaches TO retailerswish_app USING (business_id = current_business());
-- The team sees its own entries and the copies that it sent, never what a shop wrote for itself.
CREATE POLICY panel ON breaches TO retailerswish_panel
    USING (business_id IS NULL OR source_id IS NOT NULL);
GRANT SELECT, INSERT, UPDATE (title, found_at, happened, what, extent, consequences, measures, advice, cause,
    remedy, board_told_at, board_report_at, people_told_at, people_told_how, closed_at)
    ON breaches TO retailerswish_app, retailerswish_panel;

-- ---- Who opened personal data ----

CREATE TABLE access_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL,
    user_id     uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    what        text NOT NULL,
    subject     uuid,           -- the one record that was opened, if it was one
    ip          text NOT NULL,
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON access_log (business_id, id);
CREATE INDEX ON access_log (business_id, user_id, at);

-- ---- Forgetting. Only the nightly job of the database's owner does it: app/forget.py. ----

ALTER TABLE parties
    ADD COLUMN erase_on  date,          -- they asked for it, and it happens on this day
    ADD COLUMN erased_at timestamptz;
GRANT UPDATE (erase_on) ON parties TO retailerswish_app;
ALTER TABLE employees ADD COLUMN erased_at timestamptz;
ALTER TABLE subscriptions ADD COLUMN erase_on date;  -- a closed shop's data goes on this day

-- True only inside that job. The web servers cannot switch it on for themselves.
CREATE FUNCTION forgetting() RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT coalesce(current_setting('app.forgetting', true), '') = 'on' AND NOT EXISTS (
        SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid JOIN pg_roles u ON u.oid = m.member
        WHERE u.rolname = session_user AND r.rolname IN ('retailerswish_app', 'retailerswish_panel'))
$$;
CREATE OR REPLACE FUNCTION refuse_ledger_change() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF public.forgetting() AND TG_OP <> 'TRUNCATE' THEN RETURN NULL; END IF;
    RAISE EXCEPTION '% cannot be edited', TG_TABLE_NAME;
END $$;
CREATE OR REPLACE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF public.forgetting() AND TG_OP <> 'TRUNCATE' THEN RETURN NULL; END IF;
    RAISE EXCEPTION 'the change log cannot be edited';
END $$;

-- Sign-ins and errors help to find out about a breach, and are now kept for a year.
DROP POLICY own_business_old ON sign_ins;
CREATE POLICY own_business_old ON sign_ins FOR DELETE
    USING (business_id = current_business() AND at < now() - interval '1 year');

-- The privacy notice of a shop is open to everyone, even while its online page is closed.
CREATE FUNCTION find_privacy_shop(p_code text) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT b.id FROM businesses b JOIN subscriptions s ON s.business_id = b.id
    WHERE b.code = p_code AND s.state <> 'closed'
$$;
REVOKE EXECUTE ON FUNCTION find_privacy_shop FROM PUBLIC;
GRANT EXECUTE ON FUNCTION find_privacy_shop TO retailerswish_app;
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
    # The change history must not write down once more what is being forgotten.
    source = run("SELECT pg_get_functiondef('log_change'::regproc)").fetchone()[0]
    changed = source.replace("BEGIN\n", "BEGIN\n    IF forgetting() THEN RETURN NULL; END IF;\n", 1)
    assert changed != source
    run(changed)
    source = run("SELECT pg_get_functiondef('report_error'::regproc)").fetchone()[0]
    changed = source.replace("interval '90 days'", "interval '1 year'")
    assert changed != source
    run(changed)
