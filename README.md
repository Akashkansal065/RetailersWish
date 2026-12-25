# RetailersWish

An ERP for retail shops, medical stores and distributors in India: billing that also works without
internet, barcodes and labels, items, stock, purchases, customer and supplier
dues, expenses, cash closing, accounts and reports. It handles several stores, sizes
and colours, batches, serial numbers, offers, loyalty points, orders, deliveries and
an online page where customers order. It makes files for GSTR-1, e-invoices, e-way
bills and Tally, and compares supplier bills with GSTR-2B from the GST portal. It also keeps staff attendance and advances, and makes
salaries and payslips. Every tab has its own permissions, set for each role.

Expenses can carry GST and reverse charge, and can repeat every month. There are member levels, instalments with
interest, repairs and alterations, daily deliveries such as milk, labels from a weighing scale, scanning with
a phone's camera, and repacking of bulk goods. The owner sees sales charts, slow stock and what each supplier charges.

Kits such as gift hampers take their parts from stock, and recipes make sweets from ingredients. Freight becomes part
of what goods cost, and goods can come in before their bill. Goods can be held for an order, stores can ask each other
for goods, and each cashier's shift is counted. There are coupons, several barcodes for an item, rules for the bank
statement, equipment that loses value, profit by store, and accounts that customers open on a phone.
Dues can be let go, batches called back, and the shop's own holidays and bonuses are part of the salaries.

With accounts of its own a shop can let customers pay through Razorpay, send bills and reminders on
WhatsApp by itself, and send e-invoices without a file. An assistant (Claude) can read photos of supplier
bills, answer questions about the shop, and prepare a payment or an expense that someone tells it about, for that
person to check and save. It is off until the owner turns it on.

Medical stores get prescriptions, loose tablets, the Schedule H1 register and refill
reminders. Distributors get beats, field orders on a phone, free goods, price lists,
collections, loading sheets, visit places, sales targets, and crates that come back with their deposits.

A new shop gets a list of first steps, and can bring its items, stock, customers, suppliers and balances from Tally's XML
file, or from the Excel lists of Vyapar, Marg and others. Scanning a new item fills in its name, HSN code, GST rate and MRP
when the shared product list has it. The menu has a search and pinned pages. Owners get alerts on their phone, see cashiers
side by side, and are told on a supplier bill when goods cost more and what is still earned.

A supplier and a shop that both use the app can be connected: orders and returned goods go over, and bills and credit notes come back without typing. Bills of
other suppliers can come from an Excel or CSV file, and known customers can order from their account link. Receipts can go
straight to a receipt printer, a scale can send the weight, and a second screen shows the bill to the customer.

People sign in with a shop code and username, or with their email address or phone, by
password, by a code sent by email or SMS, or with Google. They can add a second step with an authenticator app.

Shops sign up by themselves, start with a free trial and pay for a plan through
Razorpay. They can buy add-ons, such as e-invoices, more people or another store. Each
owner has an admin area for staff, roles, sign-ins and the subscription.
Privacy pages follow India's Digital Personal Data Protection Act: notices in English and Hindi,
consent, requests to see or erase data, breach records and a list of who opened personal data.

Whoever runs the service has a separate panel for all shops, plans, payments, support
questions, errors and encrypted keys, with roles for a support team.

It is ready to try in one pilot shop. It has not yet been used in a real shop,
so check printed bills, the accounts and the government files with an accountant
first. The screens are also in Hindi, Gujarati, Marathi and Tamil, which someone who speaks them should read first. The look follows `DESIGN.md`.

- `deploy`: how to put it on a live server, with HTTPS and nightly backups.
- `backend`: the server (Python, FastAPI, PostgreSQL).
- `frontend`: the screens (TypeScript, React).
- `docs/erpnext-study`: what ERPNext does, compared with this, and what was built from it.
- `.github/workflows`: the tests that run on GitHub after every push.
- `shared`: tax, offer and price examples that the server and the screens must both get right.

## Try it on your own computer

Start the server as described in `backend/README.md`, after building the screens:

```sh
cd frontend && npm install && npm run build
```

Then open http://localhost:8000. While changing the screens, `npm run dev` in
`frontend` shows each change at once.
