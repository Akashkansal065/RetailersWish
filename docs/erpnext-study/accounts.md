# Accounts, money and fixed assets: ERPNext compared with RetailersWish

ERPNext paths are relative to `erpnext/erpnext`. Ours are relative to the repo. Rules are in our own words. Read from source only; nothing was run.

## Features

### 1. Payments, advances and allocation to bills
- A payment may be split over bills; an allocation above the bill's outstanding is refused, checked again against fresh figures at save (accounts/doctype/payment_entry/payment_entry.py:520-531, 599-662).
- Paid and received amount must be above zero (payment_entry.py:888-894). A payment through a bank account needs a reference number and date (1556-1562).
- What is not allocated stays as an advance (1401). Cancelling restores the bills' outstanding (414-440).
- The payment has its own posting date, so yesterday's payment can be entered today.

Ours: **partly**. Payments, automatic advance and cancel by a reversing entry: backend/app/parties.py:237-258, 132-155. Orders with advance: sale_orders.py:143-171. Differences: a payment names no bill, oldest dues are always settled first (dues.py:1-26); no date can be given (`Payment` money.py:20-22, `PartyPayment` parties.py:80-82); the reference is only a free note (frontend/src/pages/Parties.tsx:229). Expenses have no date either (`Expense` money.py:63-69); only the supplier's bill date for GST.

### 2. Payment reconciliation and undoing it
- Lists unallocated payments, journals and credit notes next to open bills (accounts/doctype/payment_reconciliation/payment_reconciliation.py:154-174, 386-426).
- Allocates in order: each payment fills the first open bill, the rest goes to the next (493-559).

Ours: **not needed as a tool**, because oldest-first is worked out when read (dues.py:20-26). What is missing is a **list of the bills that are still open**. No screen has it (searched unpaid, bill-wise, outstanding, open bills). Tally export even says bill-wise is off (tally.py:60).

### 3. Payment terms, due dates and discount for paying early
- Terms split a bill in portions that must add up to 100%, without duplicates (accounts/doctype/payment_terms_template/payment_terms_template.py:33-55).
- Discount applies only when the term is unpaid, not discounted before, and the payment date is on or before the discount date (payment_entry.py:3712-3737). The date counts from the bill, or from the end of its month (accounts/services/payment_schedule.py:465-474).
- The discount is booked to its own account; optionally the tax part is split out (payment_entry.py:3771-3875).

Ours: **partly**. Customers have credit days and bills keep their due day (sales.py:353-358, printing.tsx:158); instalments exist (instalments.py). Missing: credit days for **suppliers** (only `NewCustomer` has them, parties.py:46-49), so supplier dues are never "overdue" (dues.py:31-34; Reports.tsx hides that column for suppliers). Missing: discount or other deduction inside a payment.

### 4. Write-off and small differences
- A payment can carry deductions to any account, such as bank charges, discount or write-off (payment_entry.py:1783, 3771).
- A journal can fill itself with all open customer or supplier bills below an amount and one balancing line (accounts/doctype/journal_entry/journal_entry.py:964-1000).

Ours: **missing** in general. `customers` and `suppliers` accounts are closed to journals (accounts.py BUILT_IN, manual False; check in add_journal, accounts.py:260ff). The only way out is a credit note on a particular bill (notes.py:73-147), which also lowers GST and cannot be used on an opening balance. A fake cash payment would make the drawer wrong. (Searched bad debt, write off, written off, forgive, settle.)

### 5. Customer who is also a supplier
- One link per pair; a party cannot be linked twice or in both directions (accounts/doctype/party_link/party_link.py:25-68).
- With the setting on, submitting a bill moves its outstanding to the main party by a journal (accounts/services/internal_transfer.py:64-83, services/advances.py:261-330).

Ours: **missing**. `parties.kind` is one or the other and nothing links or offsets them. "Contra" is only a Tally voucher type (tally.py:71).

### 6. Supplier on hold
- Hold for bills, payments or everything, with an optional release date (buying/doctype/supplier/supplier.py:109-115); checked in orders, receipts, bills, payments, and journals that pay them (controllers/accounts_controller.py:165-198).

Ours: **missing**, low value. Claims to suppliers are followed up already (follow_up.py:21-60).

### 7. Credit limit and overdue block
- Above the customer's overdue threshold (else their group's) a bill is refused, unless the person has the bypass role (selling/doctype/customer/customer.py:732-775). Customer journals check the credit limit (journal_entry.py:535-551).

Ours: **have**. Limit and overdue are flagged, with a permission to override (sales.py:316-326, `customers.limits.edit`). We flag instead of block, because counters work offline.

### 8. Reminders with interest (dunning)
- Only bills past due on the notice date; amount may not exceed what is unpaid (accounts/doctype/dunning/dunning.py:160-300, posting-date check in validate_overdue_payment_references).
- Interest = unpaid × yearly rate / 365 × days late. If an earlier notice was paid, days count from that notice (validate_overdue_payments, get_paid_dunning_dates). Plus a fixed fee.
- Level = earlier notices + 1 (356-373). Text per language. Interest goes to income when paid.

Ours: **partly**. WhatsApp reminders repeat after a number of days (automatic.py:73-88); a Remind button (Reports.tsx:131). Interest exists only for instalments (instalments.py:51-80). No late interest on ordinary dues, no reminder count.

### 9. Statements of account
- Per customer, ledger or open bills, optional ageing table; repeats daily to quarterly by email (accounts/doctype/process_statement_of_accounts/process_statement_of_accounts.py:204-267, 586-601).
- Customers without entries are skipped (229). Customers can be picked by group, territory or salesperson.

Ours: **have**, better suited: a live link (statements.py), monthly WhatsApp (automatic.py:91-113), CSV (Parties.tsx). Lacks the ageing summary and open bills (see 2). No printed statement.

### 10. Receivables and payables by age
- Age from posting date, due date or supplier's bill date (accounts/report/accounts_receivable/accounts_receivable.py:832-867). Can show payments dated later, such as post-dated cheques (675-717, 780-808).

Ours: **partly**. Dues by age for both sides with 30/60/90 (dues.py:37-56). Counts from entry date only. An **opening balance counts from the day it was typed** (`insert_party`, parties.py:158-165, writes one entry without a date), so old dues look new for three months.

### 11. Opening bills
- Each old bill with its own date, due date and amount, can create missing parties; books against a temporary opening account (accounts/doctype/opening_invoice_creation_tool/opening_invoice_creation_tool.py:120-168).

Ours: **partly**. One lump sum per person, also by file (parties.py:43, 263-343). No date, no bill number.

### 12. Cheques, clearance and bounced cheques
- Cheque number and date on bank entries (journal_entry.py:553-562). Clearing date may not be before the posting or cheque date; a matched voucher must be unmatched first (accounts/doctype/bank_clearance/bank_clearance.py:164-219).
- A report finds entries cleared before their own date (accounts/report/cheques_and_deposits_incorrectly_cleared).

Ours: **partly**. Salespeople record number and date (field.py:271-287). Confirming books it to the bank and lowers the dues **at once, also when the cheque is dated next month** (field.py:323-349). `cheque_date` is only displayed. Cheques at the office are a note. A bounce is "Cancel payment" without charge or mark (no hits for bounce, dishonour, post-dated).

### 13. Printing cheques
- Positions in cm per bank for payee, date, words, figures and crossing (accounts/doctype/cheque_print_template/cheque_print_template.py:55-147).

Ours: **missing**. Some distributors would use it; most now pay by UPI or NEFT. Low.

### 14. Payment receipts
- A payment entry has a printable form.

Ours: **missing**. A customer's dues payment gives no paper or message (nothing in printing.tsx or Parties.tsx; searched payment receipt, receipt voucher). Common in wholesale.

### 15. Payment requests and payment orders
- Requests for one bill may not add up to more than the bill (accounts/doctype/payment_request/payment_request.py:363-388). A payment order bundles requests for the bank and refuses paid ones or ones in another order (accounts/doctype/payment_order/payment_order.py:86-160).

Ours: **partly**. Razorpay links for counter and online orders (pay.py:58-80), UPI QR on bills (printing.tsx:187). No link to pay old dues; the statement shows the shop's UPI ID (statements.py show). Payment orders: not needed.

### 16. Bank statement matching
- Allocates one line over several vouchers; duplicates of a voucher refused (accounts/doctype/bank_transaction/bank_transaction.py:98-112, 179-247). Fees kept by the bank are handled (330-362).

Ours: **have**. Import without duplicates, match, record, ignore, undo, card fee (bank.py:128-254, Bank.tsx). Missing: recording a customer's or supplier's payment **from the line**; the screen tells you to go elsewhere (Bank.tsx, "goes on their own page").

### 17. Rules for bank lines
- First match by a priority that the user orders (accounts/doctype/bank_transaction_rule/bank_transaction_rule.py:90-102, 279-317).
- Direction, least and most amount, and any one of several text checks: contains, starts, ends, regex (179-225).
- Result: one account, several accounts by formula, a party payment, or a transfer (104-138). A rule only **marks** the line; a person makes the entry (320-324).

Ours: **partly** (bank.py:59-93, 202-228). All words must occur, longest rule first, and matching **writes the journal at once**. No amount limits, no party.

### 18. Finding the party of a bank line
- By saved account number first, then by similar name with a score above 80, and nothing when two tie (accounts/doctype/bank_transaction/auto_match_party.py:21-35, 142-167).

Ours: **missing**. Suggestions use only equal amount within 7 days (bank.py:18, 50-56).

### 19. Several bank accounts
- Each way of paying points to an account per company (accounts/doctype/mode_of_payment, mode_of_payment_account).

Ours: **partly**. Extra bank accounts exist and can be matched (accounts.py NewAccount; bank.py:28-31), but payments, purchases and expenses always go to the one `bank` (money.py:17). Money in the second bank needs a journal each time.

### 20. Journal entries and templates
- Debits equal credits, no line with both or neither (journal_entry.py:689-717). Party lines with an advance direction check (564-588). Templates (accounts/doctype/journal_entry_template).

Ours: **have** the core (accounts.py:260-301, cancel 330-368, "Move money" form). No party lines and no copying or repeating of a journal. Only expenses repeat (money.py:155-217), which does not fit a loan instalment.

### 21. Locking periods and closing the year
- Period locks per document type with an exempt role, no overlap, no future end (accounts/doctype/accounting_period/accounting_period.py:36-79, 119-153). Freezing date (accounts/services/gl_validator.py:99).
- Year closing moves profit into equity, periods in order, no later closing may exist (accounts/doctype/period_closing_voucher/period_closing_voucher.py:75-162).

Ours: **have**. One lock date with its own permission (accounts.py books_lock and lock_books; core.py:138-142). Year closing **not needed**: earlier profit is calculated (accounts.py books).

### 22. Budgets
- Per expense account and cost centre, above zero, no overlapping years, not below what is spent already (accounts/doctype/budget/budget.py:110-177, 222-261).
- Spread over months; Stop, Warn or Ignore for the year and for the months so far; an approver role overrides; credits always pass (414-456, 541-579).

Ours: **missing** (no hits for budget, spending limit). A shop would want only a monthly warning per expense category.

### 23. Cost centres and sharing costs
- Shares above 0 that add up to 100 (accounts/doctype/cost_center_allocation/cost_center_allocation.py:71-87). Split with cumulative rounding, so nothing is lost (accounts/general_ledger.py:212-236).

Ours: **partly**. Profit by store (reports.py:128-164). Journals belong to no store and shared costs (head office rent, depreciation) cannot be shared out; equipment has no store.

### 24. TDS on suppliers
- Rate rows by date without overlap; total threshold not below the single one (accounts/doctype/tax_withholding_category/tax_withholding_category.py:46-91). Lower-deduction certificates up to their limit (175-207).
- Applies when the bill reaches the single limit or the year's total is reached; once deducted, always deducted; optionally only on the excess (accounts/doctype/tax_withholding_entry/tax_withholding_entry.py:704-757).

Ours: **partly**. Salary TDS (payroll.py:141, migration 0025). `tds_due` accepts journals. Nothing for rent, contractors, commission or suppliers, and nothing for TDS a customer deducted. Only shops above the audit limit need it.

### 25. Ledger health, reposting
- Finds vouchers whose sides differ and mismatches between ledgers (accounts/utils.py:2935-2960).

Ours: **not needed**. Books are a view, nothing is stored twice (migration 0010); the `clearing` account shows what does not add up.

### 26. Deferred income and expense
- Spreads a service bill over its months by days or months (accounts/deferred_revenue.py:288-375).

Ours: **missing, not needed** at this size. A yearly insurance can be spread with journals.

### 27. Invoice discounting, bank guarantees
- accounts/doctype/invoice_discounting/invoice_discounting.py:63-86, accounts/doctype/bank_guarantee/bank_guarantee.py:45-55.

Ours: **not needed**.

### 28. Cash flow
- Profit + depreciation, less changes in receivables, payables, stock, other balances; then equipment; then owner and loans. The total equals the movement of cash and bank (accounts/report/cash_flow/cash_flow.py:138-207).

Ours: **missing** (no hits for cash flow or similar). Our groups already allow it (accounts.py GROUPS). Answers "I made a profit, where is the money?".

### 29. Ratios
- Current, quick, debt to equity, gross and net margin, debtor, creditor and stock turnover from average balances (accounts/report/financial_ratios/financial_ratios.py:190-297).

Ours: **missing**; margin per item exists (Reports.tsx). Only days of stock, days customers take to pay and days we take to pay are useful here.

### 30. Profit and balance over several periods
- Statements by month, quarter or year side by side.

Ours: **partly**. One period (accounts.py books, Books.tsx). Sales alone are compared (insights.py trend).

### 31. Ledgers, day book, registers, gross profit
- General ledger with opening and closing (accounts/report/general_ledger), sales and purchase registers, gross profit by several groupings (accounts/report/gross_profit).

Ours: **have**. Account entries with running balance (accounts.py:179-206), day book (money.py:289-316), GST summary and profit reports (reports.py). Gross profit cannot be grouped by customer or salesperson (reports.py:112).

### 32. Fixed assets: buying and depreciation
- Comes from a purchase bill, so supplier, GST and payment are booked (assets/doctype/asset/asset.py:595-670).
- Straight line = what is left / periods left. Falling = the value at the start of the financial year × rate / 12 (assets/doctype/asset_depreciation_schedule/depreciation_methods.py:29-31, 97-110). First and last period by days (deppreciation_schedule_controller.py:415-459).
- With earlier depreciation, the number of periods already booked is **required** (asset.py:785-796).
- Each asset is posted by itself; a failure is logged, reported and does not stop others (assets/doctype/asset/depreciation.py:53-86).

Ours: **have** both methods with whole months (assets.py:75-86). Differences: no GST or supplier (asset cost only), no by-day first month, one bad asset stops all, no store, no category defaults.

### 33. Selling or scrapping an asset
- Not in the future, not before purchase, not before the last depreciation date (depreciation.py:405-427). Depreciates up to the day of disposal (deppreciation_schedule_controller.py:386-413). Scrapping can be undone (depreciation.py:483-494); cancelling the entry behind it directly is blocked, and cancelling a depreciation entry gives the value back to the asset (accounts/doctype/journal_entry/services/asset_service.py:131-197).

Ours: **partly** (assets.py:122-152). No undo, no part month, and journals can be cancelled without the asset knowing (see Possible bugs).

### 34. Asset repair, servicing, moving, revaluation
- Repairs may be added to the value and lengthen the life (assets/doctype/asset_repair/asset_repair.py:235-262, 422-426). Servicing tasks with next date from the last completion (assets/doctype/asset_maintenance/asset_maintenance.py:42-60, 184-197).

Ours: **missing**. Only a "next service / warranty / insurance until" date is useful, next to the licence warnings (licences.py). The rest is not needed.

### 35. Overbilling
- Billed amount may pass the ordered or received amount only by an allowance, or with a role (accounts/services/billing_validation.py:41-75).

Ours: different by design: the bill replaces the receipt (purchases.py:154-171). Outside this area.

## Worth building

| # | What is missing | Rule to implement | Size | Where |
|---|---|---|---|---|
| 1 | Write off or adjust dues | "Let go" on a party: amount up to the balance, reason needed, own permission. Customer: dues down, `expense:Bad debts` or `Discounts` up. Supplier: dues down, other income up. No GST change. Cancel reverses. Same mechanism for a deduction inside a payment (bank charge, discount, TDS deducted) | M | party_entries kind, postings, parties.py, Parties.tsx |
| 2 | Date and reference on payments and expenses | Date optional: not future, after the lock. Cash stays today, because drawer and shifts count by time. Reference as its own field, used by bank matching | S | money.py, parties.py, Money.tsx, Parties.tsx |
| 3 | Party payment from a bank line | "Customer or supplier paid" on a line: writes the party payment to that bank on the line's date and matches it. Suggest one party when the name or phone occurs in the text and no other fits | M | bank.py, Bank.tsx |
| 4 | Open bills per party | Oldest first: bills less returns and payments, with due day and days late. Show on ledger, statement link and salesperson's phone. Opening dues get a date | M | dues.py, statements.py, field.py, parties.py |
| 5 | Supplier credit days and "to pay" list | Credit days on suppliers, count from the supplier's bill date; list by overdue, 7 days, 30 days; total on Today | S | parties.py, dues.py, Reports.tsx |
| 6 | Cheque register | Waiting until the cheque date; cannot be banked before it. States: in hand, banked, cleared, bounced. Bounce restores dues and may add a charge. Also cheques given | M | field.py, new table |
| 7 | Set off customer against supplier | Link one customer and one supplier, each once. Button moves the smaller balance; both ledgers show it; cancel reverses both | S-M | parties.py, postings |
| 8 | Payments through a second bank | Choose the bank account when the method is bank, UPI or card; default as now | M | money.py, postings, forms |
| 9 | Payment receipt | Numbered slip or WhatsApp text with amount, method and balance left | S | printing.tsx, parties.py |
| 10 | Equipment bought with GST or on credit, and undo | Tax like expenses, or supplier dues; cancel an asset with its entries | M | assets.py, gst_figures |
| 11 | Where the money went | Cash flow from existing groups; must equal the movement of cash and bank | S | accounts.py, Books.tsx |
| 12 | Profit by month side by side | Same report for each month of the year, and last year | S | accounts.py, Books.tsx |
| 13 | Late interest on dues | Yearly rate per shop, days after due day / 365, not twice for the same days; as a debit note because of GST | M | instalments.py helper, notes.py |
| 14 | Repeat or copy a journal; share a cost between stores | Copy with a new date; monthly repeat; shares above 0 adding to 100, last share takes the rounding | S-M | accounts.py, jobs.py |
| 15 | Monthly limit per expense category | Warn when entering, never block | S | money.py |
| 16 | Service, warranty and insurance dates of equipment | Warn 60 days before, like licences | S | assets.py, licences.py |
| 17 | TDS on rent, contractors, commission | Rates and limits as dated settings, yearly total per PAN. Ask an accountant first | L | later |

## Possible bugs in our code

Found by reading, not by running.

1. **assets.py:89-119, 34-52**: `bought` has no earliest date, but journals refuse years before 2000 (accounts.py add_journal). One asset with a mistyped year (0204) and "It is in the books already" makes `lose_value` fail for the whole shop, every ten minutes. `gone` calls it too, so nothing can be marked as sold. Assets cannot be edited or deleted.
2. **accounts.py:330-368 with assets.py**: a depreciation, purchase or "gone" journal can be cancelled under Journal entries. `asset_steps` and `ended` stay, so the equipment page and the balance sheet differ for good.
3. **Equipment.tsx:54 / assets.py:70-72**: the form asks for the cost without claimable GST and then credits the bank with only that. ₹50,000 + ₹9,000 GST leaves the bank ₹9,000 too high, and the credit never reaches the GST sheets.
4. **Equipment.tsx GoneForm / assets.py:141-148**: the hint says to make a bill as well if GST applies. Bill and "Money you got" then both book the money and the income.
5. **assets.py:43-47**: old equipment with "Lost before" keeps `starts` at the month it was bought (the form sets it). The past months are then written again on top. ERPNext requires the count of booked periods.
6. **assets.py:139**: sold on 10 December after December was written is accepted (`last` is the 1st), though that month's entry is dated the 31st. The books show negative equipment in between.
7. **bank.py:34-56, 202-217**: cancelled journals are still offered as matches. Undo a wrong rule entry, cancel it, press Match (or load the next file): the line matches the cancelled entry again, and its reversal stays open for ever.
8. **bank.py:224-226**: with several stores and none chosen, `one_store` refuses, and all matches of that run are lost too. A statement line with a future or pre-2000 date does the same.
9. **bank.py:59-63**: words match inside words. A rule "int" takes "POINT" and "PRINT", and entries are written without asking.
10. **reports.py:137-163**: later freight counts twice: once as the expense, once in the raised cost of goods sold (purchases.py:215-241; `cost` movements are not in `corrections`).
11. **reports.py:137-163**: left out though the books have them: supplier credit and debit notes, freight on a purchase that is not spread, goods lost in a transfer. A credit note after the GST cut-off lowers the books by its tax, but not this report (compare `taxed` in migration 0010).
12. **shifts.py:22-31**: cash that a closing moves to the safe (money.py:264-283) during a shift is still expected from the cashier, who then looks short by that amount.
13. **stock.py:128-131 through receipts.py:115-127**: when more was sold than the older stock before the bill came, taking the receipt out makes stock zero or less, and the bill then sets the average to its own cost. 5 at ₹10, receipt of 10 at ₹100, 9 sold, then the bill: the 6 left jump from ₹420 to ₹600.

Receipts part of `postings` (migration 0027): signs, reversal date and voucher ids are right; no bug found.
