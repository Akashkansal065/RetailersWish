"""Businesses, stores, roles, users, sessions and the change log.

How one business is kept apart from another:

* Every table carries a business_id, and row level security shows the web server
  only rows of the business set for the current transaction. With none set, it
  sees nothing.
* The web server connects as a member of retailerswish_app, which owns no tables
  and so cannot switch those rules off.
* Foreign keys include business_id, because foreign key checks ignore row level
  security.
"""

from alembic import op

revision = "0001"
down_revision = None

SCHEMA = r"""
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'retailerswish_app') THEN
        CREATE ROLE retailerswish_app NOLOGIN;
    END IF;
END $$;
GRANT USAGE ON SCHEMA public TO retailerswish_app;

CREATE FUNCTION current_business() RETURNS uuid
LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.business_id', true), '')::uuid $$;

CREATE FUNCTION acting_user() RETURNS uuid
LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;

CREATE TABLE businesses (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code       text NOT NULL UNIQUE CHECK (code ~ '^[a-z0-9-]{3,40}$'),
    name       text NOT NULL,
    gstin      text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE stores (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    address     text NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    UNIQUE (business_id, name)
);

-- What the permissions mean is defined in app/permissions.py. An owner role always
-- has all of them, including ones added later.
CREATE TABLE roles (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL,
    is_owner    boolean NOT NULL DEFAULT false,
    permissions text[] NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id)
);
CREATE UNIQUE INDEX ON roles (business_id, lower(name));
CREATE UNIQUE INDEX ON roles (business_id) WHERE is_owner;

CREATE TABLE users (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id   uuid NOT NULL REFERENCES businesses (id),
    username      text NOT NULL CHECK (username ~ '^[a-z0-9._-]{2,40}$'),
    name          text NOT NULL,
    role_id       uuid NOT NULL,
    active        boolean NOT NULL DEFAULT true,
    password_hash text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id),
    UNIQUE (business_id, username),
    FOREIGN KEY (business_id, role_id) REFERENCES roles (business_id, id)
);

-- Only a hash of the token is stored, so a leaked backup cannot be used to sign in.
CREATE TABLE sessions (
    token_hash  bytea PRIMARY KEY,
    business_id uuid NOT NULL,
    user_id     uuid NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL,
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON sessions (business_id, user_id);

-- Not tied to a business: it also counts attempts on names that do not exist.
CREATE TABLE login_failures (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code     text NOT NULL,
    username text NOT NULL,
    at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON login_failures (code, username, at);

CREATE TABLE change_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    at          timestamptz NOT NULL DEFAULT clock_timestamp(),
    user_id     uuid,  -- empty when the change was made from the admin command line
    action      text NOT NULL CHECK (action IN ('insert', 'update', 'delete')),
    table_name  text NOT NULL,
    row_id      uuid NOT NULL,
    before      jsonb,
    after       jsonb,
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE INDEX ON change_log (business_id, id);

-- Runs as the table owner, so the web server can cause log entries but cannot
-- write its own. Updates keep only the columns that changed.
CREATE FUNCTION log_change() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    old_row jsonb := CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) END;
    new_row jsonb := CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) END;
    any_row jsonb := coalesce(new_row, old_row);
    changed text[];
BEGIN
    IF TG_OP = 'UPDATE' THEN
        SELECT array_agg(key) INTO changed FROM jsonb_each(new_row)
        WHERE value IS DISTINCT FROM old_row -> key;
        IF changed IS NULL THEN
            RETURN NULL;
        END IF;
        SELECT jsonb_object_agg(key, old_row -> key), jsonb_object_agg(key, new_row -> key)
        INTO old_row, new_row FROM unnest(changed) AS key;
        IF 'password_hash' = ANY (changed) THEN
            new_row := new_row || '{"password": "changed"}';
        END IF;
    END IF;
    INSERT INTO change_log (business_id, user_id, action, table_name, row_id, before, after)
    VALUES (
        (CASE WHEN TG_TABLE_NAME = 'businesses' THEN any_row ->> 'id'
              ELSE any_row ->> 'business_id' END)::uuid,
        acting_user(), lower(TG_OP), TG_TABLE_NAME, (any_row ->> 'id')::uuid,
        old_row - 'password_hash', new_row - 'password_hash'
    );
    RETURN NULL;
END $$;

CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON businesses
    FOR EACH ROW EXECUTE FUNCTION log_change();
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON stores
    FOR EACH ROW EXECUTE FUNCTION log_change();
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON roles
    FOR EACH ROW EXECUTE FUNCTION log_change();
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON users
    FOR EACH ROW EXECUTE FUNCTION log_change();

CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN RAISE EXCEPTION 'the change log cannot be edited'; END $$;
CREATE TRIGGER keep_log BEFORE UPDATE OR DELETE OR TRUNCATE ON change_log
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();

ALTER TABLE businesses ENABLE ROW LEVEL SECURITY;
ALTER TABLE stores     ENABLE ROW LEVEL SECURITY;
ALTER TABLE roles      ENABLE ROW LEVEL SECURITY;
ALTER TABLE users      ENABLE ROW LEVEL SECURITY;
ALTER TABLE sessions   ENABLE ROW LEVEL SECURITY;
ALTER TABLE change_log ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON businesses USING (id = current_business());
CREATE POLICY own_business ON stores     USING (business_id = current_business());
CREATE POLICY own_business ON roles      USING (business_id = current_business());
CREATE POLICY own_business ON users      USING (business_id = current_business());
CREATE POLICY own_business ON sessions   USING (business_id = current_business());
CREATE POLICY own_business ON change_log USING (business_id = current_business());

GRANT SELECT, UPDATE (name, gstin)   ON businesses TO retailerswish_app;
GRANT SELECT, UPDATE (name, address) ON stores     TO retailerswish_app;
GRANT SELECT, INSERT (business_id, name, permissions), UPDATE (name, permissions), DELETE
    ON roles TO retailerswish_app;
GRANT SELECT, INSERT, UPDATE (name, role_id, active, password_hash) ON users TO retailerswish_app;
GRANT SELECT, INSERT, DELETE ON sessions, login_failures TO retailerswish_app;
GRANT SELECT ON change_log TO retailerswish_app;

-- Signing in happens before the business is known. These two functions are the
-- only way past row level security, and each needs an exact match.
CREATE FUNCTION find_login(p_code text, p_username text)
RETURNS TABLE (user_id uuid, business_id uuid, password_hash text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT u.id, u.business_id, u.password_hash
    FROM users u JOIN businesses b ON b.id = u.business_id
    WHERE b.code = p_code AND u.username = p_username AND u.active
$$;

CREATE FUNCTION find_session(p_token_hash bytea)
RETURNS TABLE (user_id uuid, business_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT s.user_id, s.business_id
    FROM sessions s JOIN users u ON u.id = s.user_id
    WHERE s.token_hash = p_token_hash AND s.expires_at > now() AND u.active
$$;

REVOKE EXECUTE ON FUNCTION find_login, find_session FROM PUBLIC;
GRANT EXECUTE ON FUNCTION find_login, find_session TO retailerswish_app;
"""


def upgrade():
    # The driver directly: SQLAlchemy would read the colons in the SQL as parameters.
    op.get_bind().connection.driver_connection.execute(SCHEMA)
