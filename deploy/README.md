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
The backups do not contain `SECRETS_KEY`. Without it, the saved keys (Razorpay, email, SMS, Google, GST)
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
   can try the service and not pay. "Basic" leaves out GST reports, e-way bills and
   e-invoices, and has room for 3 people and one store. "Complete" has everything.
   **Add-ons:** give those same things a price, and shops on "Basic" can buy them.
3. **Settings:** the trial, the sign-up page, your phone and email for support, and what
   goes on your invoices. Also who answers questions about personal data. Ask your accountant about the GST rate and the invoice.
4. **Keys:** the Razorpay key ID and secret, then press "Check the keys". Start with test
   keys. On Razorpay's site add a webhook with the address and event that this page shows.
5. **Keys for signing in**, all optional. Without them people use a shop code, username and
   password. With email or SMS set up, a new shop also has to confirm its address with a code.
   - *Email:* the SMTP server, port, username, password and sender's address from your mail
     provider. Then send yourself a test email.
   - *SMS:* an account at [MSG91](https://msg91.com) with an OTP template. India's rules need
     your business, a sender name and the text registered on a DLT platform first, which can
     take several days.
   - *Google:* in Google Cloud, under Google Auth Platform, make a client of the type "Web
     application" with the redirect address that this page shows, and publish the app.
6. **Assistant**, optional: an API key from [Anthropic](https://platform.claude.com). It costs you money for each
   question and each bill that it reads: a shop may ask 50 questions and read 60 bills a day, which
   `A_DAY` in `backend/app/assistant.py` sets. The model needs an account that allows 30 days of data retention.
7. **GST provider**, optional: the address, client ID, client secret and public key from a GST Suvidha
   Provider, to send e-invoices without a file. Use its sandbox first.
8. **Product list**, optional: upload an Excel or CSV file with barcodes, names, HSN codes, GST rates and MRPs, and every shop
   can fill in a new item by scanning it. The list also learns from the shops every night. Check the licence of a list from outside.
9. **Our team:** a login and a role for everyone who helps you. "Viewer" can only look.

Shops then sign up at `https://shop.example.com`. You can also add one in the panel, or
without a trial and without an end:

```sh
docker compose run --rm -it setup python -m app.admin create-business \
    --code sharma-kirana --name "Sharma Kirana" --owner "Anita Sharma" --username anita
```

## Before the first real bill

1. **Business details:** GST scheme, GSTIN, phone, and the discount limit for cashiers.
2. **Store:** the address to print on bills.
3. **Items:** scan them in, or bring them from the old software under "Move from other software". Check the GST rates and HSN codes with your accountant.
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

### Messages that go out by themselves

A shop that wants bills and reminders on WhatsApp needs its own WhatsApp Business account with Meta, and three
message templates that Meta approves. The page "Connections" in the shop shows the exact texts. The `jobs`
service sends them. `docker compose logs jobs` says how many went out, and "Connections" shows what failed.

Alerts on a phone, such as for an online order, need no account. Each person turns them on under "My account", once the app
has HTTPS. The `jobs` service sends them through the push service of the phone's browser, so the server has to be able to
reach the internet. On an iPhone the app must first be added to the home screen.

## Backups

A backup is made every night at 2:00, encrypted with `BACKUP_KEY`, restored into a temporary database to prove
that it works, and kept for 30 days. See the newest result with:

```sh
docker compose logs --tail 5 backup
docker compose ps backup      # "unhealthy" means there is no recent backup
```

**These backups are on the same server, so they are lost if the server is lost.** Let the
server copy each one to storage elsewhere. Any storage that works like Amazon S3 will do.

1. Make a bucket with another company or in another place than the server, in India if you
   can. Keep it private, turn on encryption, and add a rule that deletes files after 30 days.
2. Make a key that may only add files to this bucket (`s3:PutObject`). Someone who breaks
   into the server then cannot read or delete the copies. If the storage can keep old
   versions, turn that on too, so that a copy cannot be overwritten either.
3. Add these to `.env`, with your own values, and run `docker compose up -d`:

```sh
BACKUP_S3_ENDPOINT=https://s3.ap-south-1.amazonaws.com
BACKUP_S3_REGION=ap-south-1
BACKUP_S3_BUCKET=my-shop-backups
BACKUP_S3_KEY_ID=...
BACKUP_S3_SECRET=...
```

4. Run `docker compose run --rm backup python -m app.backup copy /backups` and look in the
   bucket for the files. From then on a failed copy is tried again every 10 minutes, and
   "unhealthy" also means that there is no recent copy.

Without such storage, copy the files yourself every day from another computer:

```sh
docker compose cp backup:/backups ./copy-of-backups
```

Once in a while, download a copy and restore it on another computer.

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

A server from before the `jobs` service existed gets it with the same command. Roles other than Owner do not
have the new tabs until somebody gives them under "Roles and permissions".

A server that was set up before the panel existed first needs `PANEL_DOMAIN`,
`PANEL_PASSWORD` and `SECRETS_KEY` in its `.env`, made as under "Install". Its shops go on
without an end date until you give them one in the panel.

A server that was set up before the backups were encrypted needs `BACKUP_KEY` in its `.env`,
also made as under "Install". Older backups can still be read.

## If someone forgets a password

With email or SMS set up, anyone whose address is in their login presses "Forgot your
password?" on the sign-in page. Otherwise an owner or manager sets a new one on the Staff tab. For the last owner, use "New
password" in the panel. For your own panel login, or when your phone with the codes is
lost, run `panel-owner` again as above.

## Changing SECRETS_KEY

Put a new key in front of the old one in `.env`, as `SECRETS_KEY=new,old`, and then:

```sh
docker compose up -d
docker compose run --rm setup python -m app.admin change-secrets-key
```

After that, take the old one out and run `docker compose up -d` again.
