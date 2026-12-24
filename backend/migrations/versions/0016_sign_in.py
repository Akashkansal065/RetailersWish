"""Signing in with an email address or a phone, by password or by a code, and with Google."""

from alembic import op

revision = "sign_in"
down_revision = "addons"

SCHEMA = r"""
-- An address may be used in several shops, because one person can work in several. It says
-- who someone is only together with a password, a code sent to it, or Google's word.
ALTER TABLE users
    ADD COLUMN email text CHECK (email = lower(email)),
    ADD COLUMN email_verified_at timestamptz,   -- when this person proved that it is theirs
    ADD COLUMN phone text CHECK (phone ~ '^\+91[6-9][0-9]{9}$'),
    ADD COLUMN phone_verified_at timestamptz,
    ADD COLUMN google_sub text,                 -- Google's own number for the account. It never changes.
    ADD COLUMN google_email text,               -- only to show which account it is
    ALTER COLUMN password_hash DROP NOT NULL,   -- some people only ever use a code or Google
    ADD UNIQUE (business_id, email),
    ADD UNIQUE (business_id, phone),
    ADD UNIQUE (business_id, google_sub);
CREATE INDEX ON users (email);
CREATE INDEX ON users (phone);
CREATE INDEX ON users (google_sub);
GRANT INSERT (email, phone) ON users TO retailerswish_app;
GRANT UPDATE (email, email_verified_at, phone, phone_verified_at, google_sub, google_email)
    ON users TO retailerswish_app, retailerswish_panel;

ALTER TABLE sessions ADD COLUMN how text NOT NULL DEFAULT 'password'
    CHECK (how IN ('password', 'email', 'phone', 'google'));
ALTER TABLE sign_ins ADD COLUMN how text NOT NULL DEFAULT 'password'
    CHECK (how IN ('password', 'email', 'phone', 'google'));

-- A code that was sent, and then the proof that its receiver typed it. Google's answer is
-- also kept here for a moment. Not tied to a business, like login_failures: at this point
-- nobody has signed in yet. Rows go after a day.
CREATE TABLE proofs (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind       text NOT NULL CHECK (kind IN ('email', 'phone', 'google')),
    address    text NOT NULL,
    for_user   uuid,                     -- set when someone signed in adds an address. Good for nothing else.
    joining    boolean NOT NULL DEFAULT false,  -- asked for on the page where new shops sign up
    code_mac   bytea,                    -- empty when no login has this address, so that no code can fit
    tries      int NOT NULL DEFAULT 0,
    ip         text NOT NULL,
    at         timestamptz NOT NULL DEFAULT now(),
    proven_at  timestamptz,
    token_hash bytea UNIQUE,             -- of the cookie that holds the proof
    google_sub text,
    name       text NOT NULL DEFAULT '',
    trusted    boolean NOT NULL DEFAULT true  -- false when Google only passes on somebody else's address
);
CREATE INDEX ON proofs (address, at);
CREATE INDEX ON proofs (ip, at);
CREATE INDEX ON proofs (at);
GRANT SELECT, INSERT, UPDATE, DELETE ON proofs TO retailerswish_app;

-- A way past row level security, like find_login. It needs an exact match, and only
-- app/sign_in.py calls it. Names of shops go to a visitor only after a password or a proof.
CREATE FUNCTION find_people(p_kind text, p_value text)
RETURNS TABLE (user_id uuid, business_id uuid, password_hash text, google_sub text, name text, role text,
               shop text, shop_code text, state text, reason text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT u.id, u.business_id, u.password_hash, u.google_sub, u.name, r.name, b.name, b.code,
           CASE WHEN s.state <> 'active' THEN s.state WHEN u.blocked_reason IS NOT NULL THEN 'person' ELSE 'active' END,
           CASE WHEN s.state <> 'active' THEN s.reason ELSE coalesce(u.blocked_reason, '') END
    FROM users u JOIN businesses b ON b.id = u.business_id JOIN subscriptions s ON s.business_id = b.id
    JOIN roles r ON r.id = u.role_id
    WHERE u.active AND ((p_kind = 'email' AND u.email = p_value) OR (p_kind = 'phone' AND u.phone = p_value)
                     OR (p_kind = 'google' AND u.google_sub = p_value))
    -- Addresses that were proved come first, so that nobody can crowd them out.
    ORDER BY (CASE p_kind WHEN 'email' THEN u.email_verified_at WHEN 'phone' THEN u.phone_verified_at END) IS NULL,
             b.name, b.code
    LIMIT 20
$$;
REVOKE EXECUTE ON FUNCTION find_people FROM PUBLIC;
GRANT EXECUTE ON FUNCTION find_people TO retailerswish_app;
"""


def upgrade():
    op.get_bind().connection.driver_connection.execute(SCHEMA)
