# Putting RetailersWish on a live server

One small Linux server runs everything: the database, the web server, HTTPS and
the nightly backup. A server with 2 GB of memory and 2 processors is a sensible
start for a pilot shop.

## You need

- A Linux server with a public IP address, with ports 80 and 443 open.
- A domain or subdomain whose A record points to that address.
- [Docker Engine](https://docs.docker.com/engine/install/) with the Compose plugin.

## Install

```sh
git clone https://github.com/Akashkansal065/RetailersWish.git
cd RetailersWish
cat > .env <<END
DOMAIN=shop.example.com
OWNER_PASSWORD=$(openssl rand -hex 24)
WEB_PASSWORD=$(openssl rand -hex 24)
END
chmod 600 .env
docker compose up -d --build
```

Use your own domain. Keep a copy of `.env` somewhere safe, and never put it on GitHub.

Then create the shop. It asks for the owner's password.

```sh
docker compose run --rm -it setup python -m app.admin create-business \
    --code sharma-kirana --name "Sharma Kirana" --owner "Anita Sharma" --username anita
```

Open `https://your-domain` and sign in with the shop code, username and password.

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

A backup is made every night at 2:00, restored into a temporary database to prove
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
docker compose run --rm -T backup sh -c \
    'pg_restore --clean --if-exists --exit-on-error --single-transaction -d "$ADMIN_DATABASE_URL"' \
    < copy-of-backups/20270101-203000.dump
docker compose up -d
```

Bills that a counter had not sent yet stay on that counter, and it sends them once
it can reach the server again.

## Updating

```sh
docker compose run --rm backup python -m app.backup create /backups
git pull
docker compose up -d --build
```

Counters keep billing while the server restarts. An open counter gets the new
version the next time its page is opened.

## If someone forgets a password

An owner or manager sets a new one on the Staff tab. For the last owner:

```sh
docker compose run --rm -it setup python -m app.admin reset-password --code sharma-kirana --username anita
```
