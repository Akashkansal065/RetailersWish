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
| Tax deducted at source on rent, contractors and large purchases | Needs an accountant to confirm the rates and limits of the Income-tax Act, 2025 |
| GSTIN lookup, accepting bills on the GST portal (IMS), download of GSTR-2B | Needs a paid GST service |
| GSTR-3B that claims only what GSTR-2B has, credit reversal for exempt sales, self-invoices for reverse charge | Needs an accountant |
| Exempt and nil-rated goods apart in GSTR-1 | Items have no mark for it yet. The totals are right, the column is not |
| Leave balances that carry over, late marks, leave requests, gratuity | Next in line for payroll |
| Other item free with an offer, points that expire, turnover discounts, interest on late dues | Next in line for selling |
| Counting by batch, buying in cases, labour and gas in the cost of what is made | Next in line for stock |
| Cheque register, payments through a second bank, a customer who is also a supplier | Next in line for money |
| Starting clean after the trial | The ledgers refuse deletion on purpose, so this needs a decision |
| Factories, projects, leads, supplier scorecards, recruitment, shares, several currencies | Not for small shops |
