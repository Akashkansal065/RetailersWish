# ERPNext compared with RetailersWish

Made on 25 December 2026 from the source code of ERPNext (commit `6d82557`), its India GST app
(`india-compliance`) and Frappe HR (`hrms`). Each study lists what ERPNext does, its exact rules with
file and line, and what RetailersWish did at that time. Line numbers of our own files have moved since.

- [selling.md](selling.md): billing, orders, prices, offers, customers
- [stock.md](stock.md): stock, batches, serial numbers, making and packing
- [accounts.md](accounts.md): payments, dues, bank, books, equipment
- [gst_buying.md](gst_buying.md): buying, GST, e-invoices, tax deducted at source
- [people.md](people.md): attendance, leave, salaries

ERPNext and its apps are under the GPL, version 3. Take ideas from them, but copy no code, unless
RetailersWish is to come under the same licence.

"Need a decision" below means that it changes what the shop owes in tax, costs money every month, or
is so large that it should be planned first.

## Built after the comparison

| Area | What |
|---|---|
| Selling | Warning or stop when stock is too low, prices typed at the counter, slab offers, expired quotations, a discount limit for each role, finding a bill by phone, item or serial number |
| Customers | Dues let go, a usual credit limit, small overdue amounts that do not stop credit, payment receipts on WhatsApp |
| Stock | Batches that are called back, shelf life, undo for what was made or packed, no expired goods in production, opening stock with batches from Excel, stock on an earlier day, losses by reason |
| Buying | Days to pay each supplier and what is due this week, warnings when a rate rises or more comes than was ordered |
| Money | Payments and expenses on an earlier day, customer and supplier payments from the bank statement, money in and out, profit month by month, profit by customer, salesperson, beat and store, equipment with GST |
| GST | No credit without the supplier's GSTIN, IGST chosen by itself for a registered customer of another state, a list of bills that may need an e-way bill |
| Staff | Shop holidays, bonuses and deductions noted during the month, a list for the bank, logins that close when someone leaves |

## Built in a second round

| Area | What |
|---|---|
| Selling | Another item free, a hint when one step more gets an offer, a customer's last bills at the counter, a discount limit for each item, commission at the rate of the day, a customer's own order number, open orders in the credit limit |
| Customers | Turnover discounts, points that expire, member levels by spending, interest for paying late, open bills of each customer and supplier, charges that come back and service contracts with visits, warranty on repairs |
| Stock | Counting by batch, buying in cases, gas, labour and by-products in the cost of what is made, a recall that follows a batch into what was made from it, units and batches that stay while there is stock |
| Buying | The same list to several suppliers, with their prices side by side |
| Money | Cheques that wait and bounce, more than one bank account, dues of the same person set off, monthly limits for expenses, dates for the service, warranty and insurance of equipment, copying a journal entry |
| GST | Credit from GSTR-2B in the GSTR-3B worksheet, credit given back, purchases without GST, exempt goods apart from nil-rated ones, the shop's own invoice under reverse charge, better matching of bill numbers, a message to suppliers who did not report, an e-way bill file for transfers, checks of GSTIN, PIN and HSN codes |
| Income tax | Tax taken off rent, contractors and fees, with rates and limits that the shop sets |
| Staff | Leave that is shared out, carried over and asked for on the phone, late marks, half days on leave, work on days off, coming and going, raises for paid months, gratuity and unused leave, things of the shop, papers that end, what staff spend from their own pocket, professional tax in February |

`backend/tests/test_staff_more.py`, `test_selling_more.py`, `test_stock_more.py`, `test_money_more.py` and
`test_gst_more.py` check the rules, and `npm run test:study` the screens.

## Built in a third round

| Area | What |
|---|---|
| Several GSTINs | A store in another state has a GSTIN of its own. Its bills, credit notes, returns, GSTR-2B and e-invoices go under it. Goods from one GSTIN to another are an invoice with GST on their cost, which the other store claims when they arrive |
| Starting clean | In its first 90 days an owner can have the practice bills taken away. It happens at night after the backup, and not once months are locked, the government knows a bill or a customer paid through Razorpay |
| GST portal | GSTR-2B without a file after a code from the portal, and the name and address of a customer or supplier from their GSTIN. Both need a GST provider (GSP), and have only met a stand-in so far |
| Small ones | Points for each member level, journal entries that repeat every month, a cost that several stores share, attendance from the file of a fingerprint device |

`backend/tests/test_several_gstins.py`, `test_clean_start.py`, `test_gst_portal.py` and `test_small_extras.py` check the rules,
and `npm run test:gstins` the screens.

The 14 features that were agreed before (freight in the cost, kits and recipes, shifts of cashiers, profit by
store, goods held for orders, goods before their bill, requests between stores, ordering in time, coupons,
several barcodes, who bought a batch, monthly accounts, bank rules, equipment) are built as well.

## Built after looking at rival products

This round did not come from ERPNext, but from what Marg and similar products offer.

| Area | What |
|---|---|
| Buying | Supplier bills from an Excel or CSV file, and the app remembers what each supplier calls an item |
| Two shops | A supplier and a shop that both use the app: purchase orders go over, and bills come back without typing |
| Customers | Ordering from the account link, at the customer's own prices, with free goods |
| Sign-in | A code from an authenticator app, with spare codes for a lost phone |
| Counter | Receipts straight to a USB, Bluetooth or serial printer, the cash drawer, the weight from a scale, a second screen for the customer |
| GST | A worksheet for GSTR-9 |
| Languages | Gujarati, Marathi and Tamil |

Two connected shops have to count an item in the same unit. When one sells boxes and the other counts pieces, the quantity
on the bill has to be changed by hand.

## Built for daily use

This round came from trying the app with a large made-up shop, and from looking for what takes too long.

| Area | What |
|---|---|
| Speed | GST reports and accounts of a shop with 10,000 items and 110,000 bills in a fraction of a second, and counters that fetch only what changed |
| Menu | A search, pinned pages, and closed groups. A shorter form for a new item |
| Starting | First steps for a new shop, and moving in from Tally, Vyapar, Marg and others |
| Items | A product list that all shops share fills in a new item after a scan |
| Owner | Alerts on the phone, cashiers side by side, a warning when goods cost more |
| Two shops | Returned goods and credit notes go over as well |
| Assistant | It prepares payments and expenses, and a person saves them |

The readers for Vyapar and Marg were written without real files from them. When a column is not recognised, the person chooses what it is.

## Mistakes in our code that it brought to light

All of these are fixed, and `backend/tests/test_found_by_comparing.py` keeps them fixed.

- An item on two lines of an order counted as billed twice, and a return opened a finished order again.
- Returning a bill that was paid with points gave cash, and a returned membership went on.
- Repairs and online orders with an agreed price were marked as strange.
- A bill for goods that had come earlier could change their average cost. Later freight could count twice.
- A phone sold before its supplier bill came back into stock.
- Kits were taken as freight on supplier bills, and always looked available online.
- Cancelled journal entries were offered as matches for the bank statement.
- People who left unpaid vanished from the list to pay. Former staff could still sign in.
- The income tax estimate left out months without a payslip.
- After credit was given back, its expense account was missing from the books, and the profit by store and the Tally file broke.
- The GSTR-3B worksheet stopped with an error for a month without a file from the portal.
- "MT" was reported as metres instead of tonnes. Bills without any GST went into the e-invoice file.

## Not built

| What | Why |
|---|---|
| Accepting or rejecting bills on the GST portal (IMS) | It changes something at the government, so it should first be tried in a provider's sandbox. The decisions are kept here and made on the portal by hand |
| Tax deducted on large purchases of goods | Only for buyers with a turnover above ₹10 crore |
| An e-invoice for the shop's own invoices under reverse charge | As we read the rules, bills from suppliers without a GSTIN need none |
| Passing GST on through an input service distributor | Only for businesses with several GSTINs that share services. It needs an accountant first |
| A fingerprint device that sends its times by itself | Small, and nobody asked yet |
| Selling or buying on ONDC, such as DigiDukaan | A shop's software first has to be admitted to the network, with keys and tests of its own. Orders from there would go into the online orders, like those of connected shops |
| Factories, projects, leads, supplier scorecards, recruitment, shares, several currencies | Not for small shops |

## For the accountant

These follow the rules as we know them, and the shop can change each figure. An accountant should look at them
before a shop relies on them: the rates and limits for tax taken off payments, the share of credit to give back
(rule 42 in its simplest form), gratuity and the pay for unused leave, interest on late bills with the GST of the
goods, turnover discounts that leave the GST as it is, and GST at cost on goods between two GSTINs of one business. Since
April 2025 GST on services that several GSTINs share, such as an audit, has to be passed on through an input service distributor.
The app shares only the cost, and leaves the GST with the store that paid.
