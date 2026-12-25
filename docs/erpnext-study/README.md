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

The 14 features that were agreed before (freight in the cost, kits and recipes, shifts of cashiers, profit by
store, goods held for orders, goods before their bill, requests between stores, ordering in time, coupons,
several barcodes, who bought a batch, monthly accounts, bank rules, equipment) are built as well.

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
- "MT" was reported as metres instead of tonnes. Bills without any GST went into the e-invoice file.

## Not built

| What | Why |
|---|---|
| Several GSTINs in one business | Needs a decision. It touches bill numbers, transfers, returns and the books |
| GSTIN lookup, accepting bills on the GST portal (IMS), download of GSTR-2B | Needs a paid GST service |
| Starting clean after the trial | The ledgers refuse deletion on purpose, so this needs a decision |
| Tax deducted on large purchases of goods | Only for buyers with a turnover above ₹10 crore |
| An e-invoice for the shop's own invoices under reverse charge | Needs the e-invoice service, and only large businesses have to |
| Attendance from a fingerprint device, sharing one cost between stores, journal entries that repeat by themselves, different points for each level | Small, and nobody asked yet |
| Factories, projects, leads, supplier scorecards, recruitment, shares, several currencies | Not for small shops |

## For the accountant

These follow the rules as we know them, and the shop can change each figure. An accountant should look at them
before a shop relies on them: the rates and limits for tax taken off payments, the share of credit to give back
(rule 42 in its simplest form), gratuity and the pay for unused leave, interest on late bills with the GST of the
goods, and turnover discounts that leave the GST as it is.
