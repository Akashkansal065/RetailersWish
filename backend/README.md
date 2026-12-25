# RetailersWish server

Everything behind the screens: billing, stock, purchases, dues, accounts, reports,
staff, roles, change history and backups. When the
screens in `../frontend` are built, this server also serves them.

Money is kept in whole paise, quantities in thousandths, and GST rates in hundredths
of a percent. Selling prices include GST. Bills, stock movements and money entries
are never edited. A mistake is corrected with a return or a cancelling entry.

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

## Signing in

`app/sign_in.py` holds every way in, and `app/messages.py` sends the codes and talks to
Google. Each way appears on the screens once its keys are saved in the panel.

- A code or Google gives the browser a "proof", a cookie that lasts 15 minutes. With it a
  person signs in to one of their shops, opens a shop, or adds the address to their login.
- One address can be in several shops, once in each. The server then asks which shop.
- Asking for a code never tells whether anyone uses the address. Codes are limited by
  address and by visitor, allow 5 tries and last 10 minutes. Only a keyed hash is stored.
- Google opens a login by its address only for Gmail and Google Workspace, which Google
  runs itself. Other Google accounts have to be connected under "My account" first.
- Changing a password or an address needs the current password, or a session that began
  with a code or Google in the last 15 minutes. That is also how a forgotten one is replaced.

## Rules for new tables

- Add a `business_id`, a row level security policy, and `business_id` in every
  foreign key. PostgreSQL then shows each request only its own business.
- Add the `log_change` trigger, so every change reaches the change history.
- Add the table to `HISTORY_NEEDS`, so the history shows it only to the right people.
- Grant `retailerswish_app` only what the web server needs.

Tests fail if a table with a `business_id` has no row level security or no
trigger.

## Stores, accounts and the online page

- Stock, bills and cash belong to a store. PostgreSQL shows a person who is limited to
  one store only that store's rows. `every_store` lifts this for one query.
- The accounts are not stored twice. The `postings` view works them out from bills,
  purchases, money entries and journals, and every voucher in it adds up to nothing.
- `/api/shop/...` works without signing in, and answers only for a shop that opened its
  page. The only other such routes are the sign-in (with codes and Google), the sign-up and
  Razorpay's calls.

## Cost, stock totals and locked months

- `items.cost` is the latest purchase cost. `items.avg_cost` is the moving average over all
  stores, and is what stock, profit and the "Sold below cost" mark use. `app/stock.py` keeps
  it right: only goods that come in with a cost change it.
- Lines without stock on a supplier bill, such as freight, can be spread over its goods. What comes on a later
  bill raises the average through `raise_cost`, only for goods that are still there.
- A kit is an item without stock. `recipes.parts_sold` says what a bill line takes instead. A return brings back
  what the bill took, even when the kit has changed.
- `app/receipts.py` takes goods in before their bill. The bill takes them out again at the same cost and brings
  them in at the real one. In the books they are a debt (`unbilled`) until then.
- `stock_totals` is the sum of `stock_moves`. A trigger writes it, so read stock from there
  and never add up the movements.
- Up to `businesses.locked_until`, journals and payslips are refused. A supplier bill with
  an earlier date is accepted, and its GST counts on `documents.tax_day`. A late bill from a
  counter is kept and marked.
- `app/gstr2b.py` compares purchases with the GSTR-2B file from the GST portal. It was
  written from the published format and has not met a real file yet.
- A store may have a GSTIN of its own (`stores.gstin`). Read the GSTIN and the state of a store from the view `store_tax`, and the
  GSTINs of the business from `app/registrations.py`. A new figure for a GST return needs a filter by GSTIN, as in `gst_figures`.

## Personal data

- A new GET route goes into `PERSONAL` in `app/access.py` when it shows names, phones, health or
  pay, so that opening it is written down. Otherwise it goes into the list in `tests/test_privacy.py`.
- A new table with personal data needs a line in `SECTIONS` of `app/privacy.py`, so that people
  can see it, and a step in `app/forget.py`, so that it ends.
- `python -m app.forget` erases what is no longer needed. Only the database's owner can. It also carries out the clean starts
  that owners asked for. A new table with a `business_id` goes into `GOES` or `STAYS` in `app/clean_start.py`.
- When the notice or the terms change, change their dates in `app/privacy.py` and in
  `frontend/src/notices.ts`.

## Restocking

- `app/restock.py` looks at every store together. `share()` first uses what one store has above its
  own target, and only the rest becomes purchase orders. Expired batches are never spare.
- It makes ordinary requests between stores and purchase orders. When an item runs low, and how much
  a store needs, are the rules in `app/orders.py` that the suggestions for one store use as well.

## Cash forecast

- `app/forecast.py` adds what has a date (dues, instalments, cheques, GST, `cash_plans`) to what is
  usual. A week never gets less than the usual pace of customers and suppliers. Late dues are never
  counted.

## Approvals and unusual activity

- A route marked `@approvals.guarded(...)` calls `approvals.require(...)` before it saves
  anything. Without a yes it answers 409 with an `approval`. To ask, the screen sends the same
  body to `POST /api/approvals`. The server tries the action, takes it back, and writes the
  text for the approver itself. After the yes the screen repeats the original request.
- A yes is for one person and exactly that body, up to that amount, once, within 24 hours.
  People with `approvals.requests.edit` need nobody, and cannot answer their own requests.
- Bills are made on the counter, so a bill only names its `approval_id`. The approval must fit
  the goods, prices and customer, or the bill keeps its marks. It is never refused for that.
- The limits are in `businesses` and are off when NULL. A new way to lower a price or to take
  stock off needs `approve_cuts` or `approve_loss` from `app/stock.py`. Price lists and offers
  have their own permissions and no approvals. An import above the limit is refused.
- `app/unusual.py` only reads. Stock there is valued at the selling price, to keep costs private.

## Subscriptions and the panel

The panel (`app/panel`) is a second web server for the people who run the service. It has
its own logins, its own permissions in `app/panel/permissions.py` and its own database
role, `retailerswish_panel`. That role sees shops, people and subscriptions, but not items,
bills or accounts. Customer details appear only in a shop's change history, which has its
own permission.

```sh
psql retailerswish -c "CREATE ROLE rw_panel LOGIN PASSWORD 'choose-one' IN ROLE retailerswish_panel"
uv run python -m app.admin panel-owner --username mayank --name Mayank
export PANEL_DATABASE_URL=postgresql://rw_panel:choose-one@localhost/retailerswish
export SECRETS_KEY=$(openssl rand -hex 32)   # keep it: the saved keys need the same one
INSECURE_COOKIES=1 uv run uvicorn app.panel.main:app --port 8001
```

- Every change in the panel has to call `member.log(...)`, or it is undone.
- `signed_in` in `app/core.py` takes away the tabs that a plan leaves out. After the last
  day and the days of grace only `.view` permissions stay, and those in `KEPT_AFTER_END`.
- A new tab is in every plan until someone takes it out of a plan in the panel.
- What a shop may use is its plan and its add-ons together. Always read that from the view
  `subscription_rights`, never from `plans`.
- Add-ons end together with the subscription. In between a shop pays for the days that are
  left. When a renewal changes the plan or the add-ons, those days are turned into as many
  as their price buys.
- `app/billing.py` works out prices and last days. A payment counts only when Razorpay
  itself confirms it, either in answer to our question or in a signed call.
- A key of an outside service goes in `KEYS` in `app/vault.py`, and is read with
  `vault.load`. It is never sent to a screen.

## Work that happens by itself

`python -m app.jobs forever` looks every ten minutes for what is due: monthly expenses, bills and
reminders on WhatsApp, and the evening email. It finds the shops as the database's owner and then does
each shop's work with the web server's limited role. A job runs again and again, so it has to notice what
is done already. Add new ones to `JOBS`.

## Outside services

- The keys of the whole service are in `KEYS` in `app/vault.py` and set in the panel. The keys of a
  shop's own accounts are in `SHOP_KEYS`, and the shop sets them under "Connections".
- `app/pay.py` believes only Razorpay itself, `app/whatsapp.py` sends only approved templates, and
  `app/gstn.py` follows the published format of the e-invoice system. That one has not met the real
  system yet: try it in a provider's sandbox first. The same is true of `app/gst_portal.py`, which fetches GSTR-2B.
- `app/assistant.py` gives Claude only reports that the person could open, without phones or addresses.
  What it reads from a bill only fills in a form.

## Two shops together

- `app/linked.py` connects a supplier and a customer who both use the app. The customer's account link is the key: the buying
  shop keeps its token, and each step runs limited to one of the two businesses. Row level security stays on throughout.
- Orders from account links and from connected shops are rows of `online_orders` with a `party_id`.
- `supplier_items` remembers which item a line on a supplier's bill was, from any source.
- `app/bill_files.py` knows the usual column names of supplier files. Add others to `COLUMNS`.

## Payroll

- Employees are people the shop pays. A login (`users`) and a salesperson are separate,
  and an employee can be linked to one of each.
- Attendance and salaries are never edited: the newest mark of a day, and the newest
  salary for a starting day, are the ones that count.
- A payslip is worked out in `app/payroll.py`. Its cost is dated in the month that was
  worked. Cancelling it puts everything back, and then a new one can be made.
- The PF and ESI rates and limits are at the top of that file. They are the rules from
  October 2026 on, so change them there when the government does. The shop's own charges to
  the PF office (EDLI and administration), are not worked out. Income tax is an amount
  that the shop sets, with an estimate in `app/pay_returns.py`, which also makes the lists for the PF, ESI and
  tax returns. The slabs at its top are for the year from April 2026. The pension wages use the PF ceiling:
  check that, because sources differ. Have an accountant check the first month.

## Backups

```sh
uv run python -m app.backup create backups/
uv run python -m app.backup check backups/20261224-103000.dump
```

`check` restores the backup into a temporary database and compares row counts.
`daily` runs both every night, which the live setup in `../deploy` uses, and copies each
backup to S3 storage when the `BACKUP_S3_` settings are there (`app/offsite.py`). Restoring on a new PostgreSQL server needs the
two roles first: `CREATE ROLE retailerswish_app NOLOGIN` and `CREATE ROLE retailerswish_panel NOLOGIN`.

## Tests

```sh
uv run pytest -n 4
```

They create and drop their own database. `TEST_ADMIN_URL` must be a login that
may create databases and roles (default `postgresql:///postgres`).
