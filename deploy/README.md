# Putting RetailersWish on a live server

One small Linux server runs everything: the database, the web server, HTTPS and
the nightly backup. A server with 2 GB of memory and 2 processors is a sensible
start for a pilot shop.

## You need

- A Linux server with a public IP address, with ports 80 and 443 open.
- Two subdomains whose A records point to that address: one for the shops, and one
  for your own panel.
- [Docker Engine](https://docs.docker.com/engine/install/) with the Compose plugin.

## Install

```sh
git clone https://github.com/Akashkansal065/RetailersWish.git
cd RetailersWish
cat > .env <<END
DOMAIN=shop.example.com
PANEL_DOMAIN=panel.example.com
OWNER_PASSWORD=$(openssl rand -hex 24)
WEB_PASSWORD=$(openssl rand -hex 24)
PANEL_PASSWORD=$(openssl rand -hex 24)
SECRETS_KEY=$(openssl rand -hex 32)
BACKUP_KEY=$(openssl rand -hex 32)
END
chmod 600 .env
docker compose up -d --build
```

Use your own domains. Keep a copy of `.env` somewhere safe, and never put it on GitHub.
The backups do not contain `SECRETS_KEY`. Without it, the saved Razorpay and GST keys
cannot be read again and have to be typed in once more. **Without `BACKUP_KEY` no backup can
be read at all**, so keep that copy apart from the backups.

Then create your own login for the panel. It asks for a password.

```sh
docker compose run --rm -it setup python -m app.admin panel-owner --username mayank --name Mayank
```

## Before the first shop signs up

Open `https://panel.example.com` and sign in.

1. **My account:** turn on the code from your phone. This login reaches every shop.
2. **Plans and prices:** give the plan a price, or make your own plans. Until then a shop
   can try the service and not pay.
3. **Settings:** the trial, the sign-up page, your phone and email for support, and what
   goes on your invoices. Also who answers questions about personal data. Ask your accountant about the GST rate and the invoice.
4. **Keys:** the Razorpay key ID and secret, then press "Check the keys". Start with test
   keys. On Razorpay's site add a webhook with the address and event that this page shows.
5. **Our team:** a login and a role for everyone who helps you. "Viewer" can only look.

Shops then sign up at `https://shop.example.com`. You can also add one in the panel, or
without a trial and without an end:

```sh
docker compose run --rm -it setup python -m app.admin create-business \
    --code sharma-kirana --name "Sharma Kirana" --owner "Anita Sharma" --username anita
```

## Before the first real bill

1. **Business details:** GST scheme, GSTIN, phone, and the discount limit for cashiers.
2. **Store:** the address to print on bills.
3. **Items:** scan them in, or import an Excel file. Check the GST rates and HSN codes with your accountant.
4. **Barcode labels:** choose items without a barcode, create one, and print. Scan a few printed labels before printing hundreds.
5. **Staff:** give every person their own login, and check what each role may do.
6. **Printing:** on each counter, choose the paper and print a test bill.
7. **Make bills:** open it once on each counter while the internet works. After that it also works without.

Ask your accountant to look at a printed bill and the GST summary before relying on them.

### Printing without the print window

Chrome shows a print window for every bill. To print at once, start Chrome on the
counter with `--kiosk-printing` and make the bill printer the default printer.

### Barcode scanners

Any USB or Bluetooth scanner that works as a keyboard and sends Enter after the
code will do. Most are sold set up this way.

## Backups

A backup is made every night at 2:00, encrypted with `BACKUP_KEY`, restored into a temporary database to prove
that it works, and kept for 30 days. See the newest result with:

```sh
docker compose logs --tail 5 backup
docker compose ps backup      # "unhealthy" means there is no recent backup
```

**These backups are on the same server, so they are lost if the server is lost.**
Copy them somewhere else every day, for example from another computer:

```sh
docker compose cp backup:/backups ./copy-of-backups
```

To restore into a new, empty server, install as above, do not create a shop, and then:

```sh
docker compose stop web backup
docker compose run --rm -T backup sh -c 'cat > /backups/20270101-203000.dump' \
    < copy-of-backups/20270101-203000.dump
docker compose run --rm -T backup sh -c \
    'python -m app.backup decrypt /backups/20270101-203000.dump |
     pg_restore --clean --if-exists --exit-on-error --single-transaction -d "$ADMIN_DATABASE_URL"'
docker compose up -d
```

Bills that a counter had not sent yet stay on that counter, and it sends them once
it can reach the server again.

The new server needs the `BACKUP_KEY` of the old one in its `.env`. What was due to be erased
is erased again in the next night. To change the key, put the new one in front of the old one
with a comma, and take the old one out after 30 days.

## Personal data (DPDP Act)

The main duties of the Digital Personal Data Protection Act start on 13 May 2027. The software
does its part. This part is yours:

1. **A lawyer** reads the terms and the privacy notices in `frontend/src/notices.ts`, in English
   and Hindi. When the wording changes, change the dates there and in `backend/app/privacy.py`,
   and every owner is asked to accept the terms again.
2. **Panel, Settings:** who answers questions about personal data.
3. **The server:** choose a provider with disk encryption and a written data protection
   agreement, and check that Indian law allows the country it stands in.
4. **After a breach:** write it down in the panel under "Data breaches" at once, and tell the
   affected shops from there. The page counts the 72 hours and writes the texts.
5. Copies of backups outside the server hold erased people too. Delete them after 30 days.

After each good backup the backup service erases what is no longer needed: customers who asked
for it or stayed away, old prescriptions, names on old bills, closed shops, and logs older than
a year. `docker compose logs backup` says how much. To run it at once:

```sh
docker compose run --rm backup python -m app.forget
```

## Updating

```sh
docker compose run --rm backup python -m app.backup create /backups
git pull
docker compose up -d --build
```

Counters keep billing while the server restarts. An open counter gets the new
version the next time its page is opened.

A server that was set up before the panel existed first needs `PANEL_DOMAIN`,
`PANEL_PASSWORD` and `SECRETS_KEY` in its `.env`, made as under "Install". Its shops go on
without an end date until you give them one in the panel.

A server that was set up before the backups were encrypted needs `BACKUP_KEY` in its `.env`,
also made as under "Install". Older backups can still be read.

## If someone forgets a password

An owner or manager sets a new one on the Staff tab. For the last owner, use "New
password" in the panel. For your own panel login, or when your phone with the codes is
lost, run `panel-owner` again as above.

## Changing SECRETS_KEY

Put a new key in front of the old one in `.env`, as `SECRETS_KEY=new,old`, and then:

```sh
docker compose up -d
docker compose run --rm setup python -m app.admin change-secrets-key
```

After that, take the old one out and run `docker compose up -d` again.
