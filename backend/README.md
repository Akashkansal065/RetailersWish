# RetailersWish server

The foundation that billing, stock and the rest will be built on: businesses,
stores, staff logins, owner and cashier roles, a change history and backups.
There are no screens yet.

## Set up

You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and PostgreSQL.
Use two database logins: one that owns the tables, for migrations, backups and
admin commands, and a limited one for the web server.

```sh
createdb retailerswish
export ADMIN_DATABASE_URL=postgresql:///retailerswish
uv run alembic upgrade head
psql retailerswish -c "CREATE ROLE rw_web LOGIN PASSWORD 'choose-one' IN ROLE retailerswish_app"

uv run python -m app.admin create-business --code sharma-kirana \
    --name "Sharma Kirana" --owner "Anita Sharma" --username anita

export DATABASE_URL=postgresql://rw_web:choose-one@localhost/retailerswish
INSECURE_COOKIES=1 uv run uvicorn app.main:app
```

Open http://localhost:8000/docs to try it. `INSECURE_COOKIES=1` is for your own
computer only. Leave it out on a real server, which needs HTTPS.

## Rules for new tables

- Add a `business_id`, a row level security policy, and `business_id` in every
  foreign key. PostgreSQL then shows each request only its own business.
- Add the `log_change` trigger, so every change reaches the change history.
- Grant `retailerswish_app` only what the web server needs.

Tests fail if a table with a `business_id` has no row level security or no
trigger.

## Backups

```sh
uv run python -m app.backup create backups/
uv run python -m app.backup check backups/20261224-103000.dump
```

`check` restores the backup into a temporary database and compares row counts.
Nothing runs these on a schedule yet, and a real server must also copy the files
to a second place. Restoring on a new PostgreSQL server needs the
`retailerswish_app` role first: `CREATE ROLE retailerswish_app NOLOGIN`.

## Tests

```sh
uv run pytest
```

They create and drop their own database. `TEST_ADMIN_URL` must be a login that
may create databases and roles (default `postgresql:///postgres`).
