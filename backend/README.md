# RetailersWish server

The foundation that billing, stock and the rest will be built on: businesses,
stores, staff logins, roles and permissions, a change history and backups.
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

## Roles and permissions

Each shop has its own roles. A role lists what it may do on each tab, such as
`staff.people.view` or `staff.people.edit`. The owner role always has everything.
New shops start with Owner, Manager, Cashier and Accountant, and can change all
but Owner. Nobody can give or take over more access than they have themselves.

To add a tab, list it in `app/permissions.py` and guard its routes with
`needs("feature.tab.view")` or `needs("feature.tab.edit")`. A test fails if a route
has no permission. `GET /api/me` returns the person's permissions, so the screens
can hide what they cannot open, but the server is what refuses.

## Rules for new tables

- Add a `business_id`, a row level security policy, and `business_id` in every
  foreign key. PostgreSQL then shows each request only its own business.
- Add the `log_change` trigger, so every change reaches the change history.
- Add the table to `HISTORY_NEEDS`, so the history shows it only to the right people.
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
