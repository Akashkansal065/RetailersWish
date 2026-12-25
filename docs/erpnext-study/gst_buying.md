# Buying and Indian GST: ERPNext and India Compliance against RetailersWish

Paths: `E/` = erpnext/erpnext, `G/` = india-compliance/india_compliance/gst_india, `I/` = india-compliance/india_compliance.
Ours: `b/` = backend/app, `f/` = frontend/src.
"Law, not in their code" marks a rule that I know of but did not find in either app. Have an accountant confirm those.

## Features

### A. Buying

#### A1. Purchase order limits: over-receipt and over-billing
- Each order row keeps a received quantity. Going over is measured as `(received - ordered) / ordered * 100` and refused when it passes the allowance by more than 0.01 points (E/controllers/status_updater.py:585-596).
- The allowance is on the item first, then global (`over_delivery_receipt_allowance`, Stock Settings; `over_billing_allowance`, Accounts Settings). A named role may go over with only a warning (status_updater.py:578-596).
- Quantity is checked for receipts, amount for bills (status_updater.py:556).
- A closed order row refuses more receipts, but still allows returns (status_updater.py:247-285).
- Goods cannot be received on a date before the order (E/controllers/buying_controller.py:154-186).

Ours: **partly**. Order state and received quantity per line are worked out (b/orders.py:37-51), and open orders count as "coming" in suggestions (b/orders.py:87). Nothing compares the bill or receipt with the order when saving: b/purchases.py:149-153 and b/receipts.py:85-88 check only supplier and store. Extra goods, or goods never ordered, pass silently.

#### A2. Rate on the bill must equal the rate on the order
- Off by default. When on, a difference of 0.01 or more from the order's (or receipt's) rate stops the bill, or only warns; a chosen role may override (E/utilities/transaction_base.py:174-215, E/buying/doctype/buying_settings: `maintain_same_rate`, `maintain_same_rate_action`, `role_to_override_stop_action`).
- Each order row also stores the last purchase rate for comparison (E/buying/doctype/purchase_order/purchase_order.py:240-251).

Ours: **missing**. The order's rate only prefills the bill (f/pages/Orders.tsx `receive`). No comparison with the order or with the last cost at entry. The report "Supplier prices" shows last prices afterwards (b/insights.py:89-120).

#### A3. Minimum order quantity, delivery days, required-by date
- Total ordered per item must reach the item's minimum, otherwise the order is refused (purchase_order.py:332-358).
- Every row needs a required-by date, not before the order date (buying_controller.py:2077-2107).

Ours: **have** in the place that matters: `order_min` and `lead_days` shape the suggestion (b/orders.py:98-116). A hand-typed smaller order is not questioned. `expected` is optional (b/orders.py:31).

#### A4. Material request and automatic reorder
- Requests for purchase or transfer, with ordered and received percentages, made automatically at the reorder level (E/stock/doctype/material_request/material_request.py, E/stock/reorder_item.py).

Ours: **have**, in a simpler form: suggestions from warning level, sales speed, incoming and held goods (b/orders.py:73-132); requests between stores (b/stock_requests.py). Automatic drafting of orders is not needed.

#### A5. Request for quotation, supplier quotation, comparison
- One request goes to several suppliers, each at most once (E/buying/doctype/request_for_quotation/request_for_quotation.py:145-148); a supplier may be barred by its scorecard (150-171).
- Quote status per supplier is Pending until every requested item is quoted (E/buying/doctype/supplier_quotation/supplier_quotation.py:201-240). A quotation has a valid-till date that cannot precede its date (176-178) and is expired by a daily job (261).
- A report puts the rates of all quotations side by side (E/buying/report/supplier_quotation_comparison).

Ours: **missing**. "Quotation" in our code is only for customers (b/sale_orders.py). Nearest: last price of every supplier (b/insights.py:89) and an order sent on WhatsApp (f/pages/Orders.tsx).

#### A6. Supplier scorecard
- Weighted criteria must total 100% and grade bands must cover 0 to 100 without gaps (E/buying/doctype/supplier_scorecard/supplier_scorecard.py `validate_standings`, `validate_criteria_weights`). Variables include days late, rejected and short quantities, answer time (supplier_scorecard_variable.py:139-520). A standing can warn or block orders (purchase_order.py:308-330).

Ours: **not needed** as built. The two useful figures, days late and quantity short, could come from `purchase_orders.expected` against receipts. We do not show them.

#### A7. Goods receipt: accepted, rejected, returned
- Received must equal accepted plus rejected (buying_controller.py:1369-1379). Rejected goods go to a separate warehouse. A setting decides whether rejected quantity is billed (`bill_for_rejected_quantity_in_purchase_invoice`).

Ours: **partly**. Goods before the bill (b/receipts.py), return of goods (b/purchases.py:288), value-only note for a short delivery billed in full (b/notes.py:1-2) all exist. Missing: a bill entered against a receipt replaces it entirely (b/purchases.py:154, b/receipts.py:115-127) without saying that the bill has 12 where 10 came.

#### A8. Supplier payment terms and due dates
- Due date = bill date plus the days of the supplier's or group's terms, or days after month end (E/accounts/party.py:767-815). A bill past it is "Overdue" (E/accounts/doctype/purchase_invoice/purchase_invoice.py:1077-1105).

Ours: **missing for suppliers**. `credit_days` exists on the table but only customer forms accept it (b/parties.py:32-54 against 46-49; b/dues.py:22-31). The supplier ageing report shows over 30, 60 and 90 days (b/dues.py:34-47, `kind=supplier`), but "overdue" is always 0, so there is no list of what to pay this week.

#### A9. Holding a supplier or a bill
- A supplier can be on hold for bills, payments or all, until a release date (E/buying/doctype/supplier/supplier.py:103-115). A bill with something outstanding can be held with a reason and a future release date (purchase_invoice.py:1043-1075).

Ours: **missing**. Only "In use" (`active`). Low value; a note on the supplier covers most of it.

#### A10. Same supplier bill entered twice
- Optional check: same number, supplier and financial year (purchase_invoice.py:1011-1035).

Ours: **have**, always on, ignoring capitals, and allowing re-entry when the first was fully returned (b/purchases.py:244-257).

#### A11. Requiring an order or receipt before a bill
- `po_required` / `pr_required`, with a per-supplier exception (purchase_invoice.py:631-672).

Ours: **not needed** for small shops.

#### A12. Freight and landed cost
- Charges spread by amount or quantity (landed cost voucher; buying_controller.py:928-1006, 1092-1155).

Ours: **have**: on the same bill (b/purchases.py:193-205) and later (b/purchases.py:215-241), only for stock still left, by value or quantity.

#### A13. Supplier's own item codes
- A code per supplier and item is put on requests (request_for_quotation.py:255, 485).

Ours: **missing**. Photo reading matches names only (b/assistant.py:149). Low value until imports of supplier bill files exist.

### B. GST

#### B1. GSTIN check digit
- 15 characters, then a base-36 check digit: multiply the first 14 characters' values by 1, 2, 1, 2..., add quotient and remainder of each by 36, and the last character is `(36 - sum % 36) % 36` (G/utils/__init__.py:558-577). Transporter IDs are exempt from it (404-406).
- The format depends on the category; UN bodies, tax deductors and collectors have their own patterns (G/constants/__init__.py:1449-1477).

Ours: **partly**. Shape only (b/fields.py:22-26; its comment admits it). Our own test GSTINs would fail (27ABCDE1234F1Z5 should end in 0), so tests need new values: 24 uses in backend/tests and frontend/tests.

#### B2. GSTIN lookup: name, address, status, returns filed
- Fetches name and address (G/utils/gstin_info.py:62), blocks a cancelled GSTIN from its cancellation date and dates before registration (G/doctype/gstin/gstin.py:184-223), refreshes after 30 days, never under 15 (gst_settings `gstin_status_refresh_interval`, gst_settings.py:399-411).

Ours: **missing**, and needs a paid API.

#### B3. Duplicate party with the same GSTIN or PAN
- Shows the other parties with that GSTIN or PAN while typing (G/utils/__init__.py:1648-1690). It does not block, since branches share a PAN. PAN is characters 3 to 12 (461).

Ours: **partly**. Excel import matches on GSTIN and phone (b/parties.py:289-330, 346). The normal form does not (b/parties.py:192-202).

#### B4. PIN code belongs to the state
- First three digits must be in the state's range (G/utils/__init__.py:465-510, `STATE_PINCODE_MAPPING` in G/constants/__init__.py:202).

Ours: **missing**. Only the shape (b/fields.py `Pincode`, b/einvoice.py:73). A wrong PIN is found only when the portal refuses the document.

#### B5. Place of supply and inter-state tax
- Sales: state from the customer's GSTIN, or the address when unregistered (G/utils/__init__.py:668-710). Purchases: supplier's state (G/overrides/transaction.py:646-676). IGST applies when place and source differ; SEZ is always inter-state (transaction.py:628-643).
- Refuses IGST inside the state, and only one of CGST or SGST (transaction.py:455-466).

Ours: **partly**. Purchases set IGST from the supplier's GSTIN (f/pages/Purchases.tsx `chooseSupplier`). A bill made from an order sets the place from the customer's GSTIN (f/pages/SaleOrders.tsx:39). A customer picked directly at the counter does not (f/pages/Counter.tsx:456 and 587), and the server check compares only two fields the same screen sent (b/sales.py:299-300).

#### B6. HSN digits by turnover
- Allowed lengths are 4, 6 and 8, never 5 or 7 (`VALID_HSN_LENGTHS`, G/constants/__init__.py:1529). A setting gives the minimum, default 6 (`min_hsn_digits`), citing Notification 78/2020 in its description (G/doctype/gst_settings/gst_settings.json). Missing or short codes stop submission (transaction.py:703-732).
- The app ships the HSN list with descriptions (G/data/hsn_codes.json), and changing an HSN's tax updates every item with it (G/doctype/gst_hsn_code/gst_hsn_code.py:21-43).

Ours: **partly**. Any 4 to 8 digits are accepted (b/items.py:25; b/gstr1.py:168; b/einvoice.py:78). No minimum setting; no HSN list. Rates are free too: 0 to 100% (b/items.py `Rate`), where their list of notified rates is 0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40 (`GST_TAX_RATES`, G/constants/__init__.py:1431).

#### B7. Invoice number rules
- At most 16 characters, starting with a letter or digit, then only letters, digits, dash and slash (G/utils/__init__.py:1249-1276, `GST_INVOICE_NUMBER_FORMAT`).

Ours: **have**. Counter codes are S1 to S999 (b/sales.py:75-81), year is 4 digits (b/core.py:186-190), so the longest is `S999/2627/000001`, exactly 16.

#### B8. E-invoice: who needs it
- Only when enabled and from an applicability date; not for customers without GSTIN; default is not to generate for a bill whose items are all nil-rated, exempt or non-GST (G/utils/e_invoice.py:552-617; `nil_exempt_e_invoice_treatment` = Do Not Generate). Sending them as taxable is marked "not recommended", because GSTR-1 then shows them as zero-rated (gst_settings.py:72-88).
- In a mixed bill the exempt part goes to other charges, not to assessable value (e_invoice.py:845-848, 1088-1098, 1213).
- 1000 lines at most (G/constants/e_invoice.py:8).

Ours: **partly**. The file and the send route take every bill to a GSTIN holder, including bills with no GST at all (b/einvoice.py:126-137, 219-222), and exempt lines count in `AssVal` (b/einvoice.py:101, 117-118). No "from" date or on/off.

#### B9. E-invoice deadlines
- Generation is refused after 30 days from the bill date by default (`e_invoice_reporting_time_limit_days` = 30; e_invoice.py:150-159). Which turnover this applies to is not in the code.
- Cancelling is allowed for 24 hours after acknowledgement (e_invoice.py:743-757); after that a credit note is needed (703-706).

Ours: **partly**. The 24 hours are explained and cancelling happens on the portal (b/einvoice.py:217; f/pages/Government.tsx:33). Nothing warns that a bill is nearing 30 days without its e-invoice.

#### B10. Self-invoice under reverse charge, and its e-invoice
- A reverse-charge purchase from a supplier without GSTIN is treated as the shop's own invoice: it must have a valid number (G/overrides/purchase_invoice.py:87-88) and is counted in GSTR-1 table 13, kind 2 (G/utils/gstr_1/gstr_1_data.py:964, sections/doc_issue.py).
- It needs an e-invoice where e-invoicing applies. Their comment cites Rule 48(4) and Notification 04/2026-CT of 26.10.2026, in force 01.01.2027 (e_invoice.py:536-543); the portal accepts them from 2026-12-15 (`E_INVOICE_FROM_PI_START_DATE`, G/constants/e_invoice.py:19). Supply types RCMDOM and RCMIMP (13-16).

Ours: **missing**. Reverse-charge expenses are supported, also without GSTIN (b/money.py:88-107), but no self-invoice is numbered or printed, and table 13 lists sales documents only (b/gstr1.py:26, b/reports.py:227-235).

#### B11. Reverse charge switched on by itself
- Optional: any purchase from an unregistered supplier above ₹5,000 (`rcm_threshold`, `enable_rcm_for_unregistered_supplier`, off by default; transaction.py:1629-1649).

Ours: **not needed**. The user ticks reverse charge on an expense (f/pages/Money.tsx:84).

#### B12. E-way bill: when, and reminders
- Default ₹50,000 (`e_waybill_threshold`), with a per-state limit or "not applicable" for moves inside a state (G/utils/e_waybill.py:2036-2078). A bill at or over the limit with goods gets status "Pending" until it has a number (G/overrides/sales_invoice.py:169-232).
- Also for returns, purchases, delivery notes and stock transfers, the last as a delivery challan (e_waybill.py:1640-1700; `E_WAYBILL_STOCK_ENTRY_PURPOSES`).

Ours: **partly**. File and direct sending for sales bills (b/einvoice.py:152-262) and a sentence about ₹50,000 (f/pages/Government.tsx:67). No list of bills over the limit without a number, no per-state limit. Only `kind = 'sale'`: a transfer between stores prints a challan (f/printing.tsx:317-350) but cannot make an e-way bill.

#### B13. E-way bill: distance, cancel, extend
- Same PIN code at both ends: more than 100 km is refused and 0 becomes 1 (e_waybill.py:1770-1792). Up to 250 lines, then grouped by HSN (`ITEM_LIMIT`, 1546-1581).
- Cancel within 24 hours (1535-1544). Extend between 8 hours before and 8 hours after expiry, and not when a transporter is assigned (1491-1513).

Ours: **partly**. "0 lets the portal work it out" (b/einvoice.py:146), which their comment says fails for equal PIN codes. The valid-until day is stored (b/gstn.py:130-131). No 250-line grouping. Cancel and extend happen on the portal, which is fine.

#### B14. GSTR-1 sections and limits
- Large inter-state bills to customers without GSTIN: above ₹2,50,000 up to 31.07.2024 and above ₹1,00,000 after (`B2C_LIMIT`, G/utils/gstr_1/__init__.py:25-28). A credit note uses the larger of its own and its bill's total (gstr_1_data.py:265-272).
- HSN summary is split into registered and other buyers from 01.05.2025 (`HSN_BIFURCATION_FROM`). Services have unit NA.
- Exempt, nil-rated and non-GST are three amounts in table 8 (sections/nil_rated.py).
- Tables 11A/11B for advances, 14 for sales through online marketplaces.

Ours: **have** for normal shops: limit (b/reports.py:21), notes follow their bill (189-193), HSN split and NA (b/gstr1.py:130-151), numbers used (154-162). Different: exempt goods are all reported as nil-rated (b/gstr1.py:124-127); no table 11 (we say none is due on goods, b/sale_orders.py:5, but an advance for a repair is a service) and no table 14.

#### B15. Locking what was filed
- Optional: no change to a bill dated up to the last filed GSTR-1, except by one role (gst_settings.py:647-681).

Ours: **have**: month lock (b/accounts.py:374-390, b/core.py:133-141); late purchases count from today (b/purchases.py:166-167); bills from offline counters are flagged (b/sales.py:327-328).

#### B16. Matching with GSTR-2B
- Rules in order: exact; near number with exact amounts; exact number within ₹1; near number within ₹1; same number with different amounts; no number but amounts within ₹1 (G/doctype/purchase_reconciliation_tool/__init__.py:102-215). Financial year must agree in all.
- "Near number": the financial year in its nine spellings, slashes, dashes and leading zeros are removed; then one contains the other, or similarity is at least 90%; the dates must be within 10 days (962-985, 1470-1495). Without a number, also 10 days, except notes (896-902).
- What is left is tried by PAN, so a bill under the supplier's other-state GSTIN is found, as a mismatch, comparing total GST (218-277, 863-866).
- Looks back to the start of the previous financial year (755-757). Can run by itself on chosen weekdays (`reconcile_on_*`), through the API.

Ours: **partly**, and good. Upload of the 2B file, amendments, same number and year with zeros and dashes ignored (b/gstr2b.py:147-158), then same amounts within ₹1 and 45 days, only if unambiguous (214-223), then by hand; one-to-one. Differences: the year inside a number is not removed ("INV/26-27/123" typed as "123" matches only when amounts agree; otherwise it says "Not entered here"); no PAN level, also not by hand, since b/gstr2b.py:334 requires the same GSTIN.

#### B17. Invoice Management System (IMS)
- Accept, reject, pending or no action per document (`ACTION_MAP`, G/constants/__init__.py:77). Pending is not allowed for every document (G/utils/gstr_2/ims.py:118). No action counts as accepted when 2B is made (G/utils/itc_claim.py:274-276).
- For credit notes the shop can declare how much credit it reverses, or none if it never claimed (ims.py:120-207).

Ours: **partly**. Accept, wait, reject and a note, as our own list (b/gstr2b.py:315-344; f/pages/GstMatch.tsx:27). Downloading and sending need the paid returns API. Nothing says that no action counts as accepted.

#### B18. Month in which input credit is claimed
- Each purchase has a claim month: the later of its own month and the 2B month; rejected or pending means deferred (itc_claim.py:258-290). The last month is November after the financial year, section 16(4) (221-226). A month whose GSTR-3B is filed cannot change (265-267), and GSTR-3B can be made by claim month (161-189; gstr_3b_report `filter_by`).

Ours: **missing link**. b/gstr2b.py:284-295 already sums what can be claimed for a month, but GSTR-3B ignores it and counts every entered purchase by bill date (b/insights.py:154-158, b/reports.py:236-241). The page only tells people to claim what 2B shows (f/pages/Insights.tsx:141). No 30 November warning for purchases; ours exists for sales credit notes only (b/notes.py:45-48).

#### B19. Credit that cannot be claimed
- A supplier without GSTIN or under composition gives no reconcilable credit (purchase_invoice.py:170-175). Items can be marked ineligible under section 17(5), and a place of supply in another state blocks credit (356-379). Blocked tax becomes part of the item's cost (G/overrides/ineligible_itc.py:42-64).

Ours: **partly**. Expenses need a GSTIN and have a "claim" tick (b/money.py:98-99, 106). Purchases have neither: b/purchases.py:126-128 takes any GST rate without a supplier GSTIN, treats it as claimable, and it reaches the books and GSTR-3B. See the bug list.

#### B20. Reversing credit: rules 42/43, 180 days
- Only a journal type "Reversal Of ITC", with the reason "rules 42 & 43" or "others", and "Reclaim"; they fill table 4(B) and 4(D) of GSTR-3B (G/constants/custom_fields.py:1384-1386; G/utils/gstr3b/gstr3b_inward_data.py:184-221, 337-383). **No formula for rule 42 and no 180-day check exists in either app.**
- Law, not in their code: rule 42 reverses common credit in the ratio of exempt to total sales; section 16(2) reverses credit on bills unpaid after 180 days.

Ours: **missing**. Table 4(B) is absent (f/pages/Insights.tsx:129-137). A journal can move the tax accounts (b/accounts.py:83-85) but does not reach GSTR-3B. Relevant to grocers who sell exempt grain next to taxed goods.

#### B21. GSTR-3B
- Tables 3.1, 3.2 (unregistered, composition and UIN), 4(A) to 4(D), 5, exported as JSON and as the official Excel utility (G/doctype/gstr_3b_report/gstr_3b_report.py:154-260, 335).

Ours: **partly**: worksheet with 3.1 (a)(c)(d), 3.2, 4(A)(3)(5) and the cash left to pay (b/insights.py:134-181). Missing: table 5 (exempt and composition purchases), 4(B), a file. Set-off order is better than theirs, which has none.

#### B22. Warning before paying a supplier
- A payment shows whether each bill was matched with the portal (G/overrides/payment_entry.py:29-72).

Ours: **missing**. b/parties.py:237 and f/pages/Parties.tsx say nothing about GST not on the portal. The data is ready (b/gstr2b.py `missing`).

#### B23. Bill of entry, ISD, SEZ, exports, job work (ITC-04), turnover record
- Turnover records exist only to share out ISD credit (G/doctype/turnover_record/turnover_record.py:56-75), not to set HSN digits.

Ours: **not needed**.

#### B24. Audit trail
- One switch forces version history on accounting documents (I/audit_trail/setup.py, utils.py).

Ours: **have**, stronger: a database trigger writes `change_log`, which refuses updates and deletes (backend/migrations/versions/0001_foundation.py:117-159).

#### B25. TDS on what the shop pays
- From April 2026 the sections are those of the Income Tax Act 2025 (I/income_tax_india/constants/__init__.py:43). Rates to 31.03.2027 in I/income_tax_india/data/tds_details.json:

| Payment | Code | Rate | One payment / year | Without PAN |
|---|---|---|---|---|
| Goods | 1031 | 0.1% of the part above | ₹50,00,000 a year | 5% |
| Rent of building | 1009 | 10% | ₹50,000 / ₹6,00,000 | 20% |
| Contractor, person or HUF | 1023 | 1% | ₹30,000 / ₹1,00,000 | 20% |
| Contractor, others | 1024 | 2% | ₹30,000 / ₹1,00,000 | 20% |
| Commission | 1006 | 2% | ₹20,000 | 20% |
| Professional fees | 1027 | 10% | ₹50,000 | 20% |

- PAN comes from the GSTIN (G/overrides/party.py:67-82). The buyer's own turnover, which decides who must deduct at all, is not in the code.

Ours: **missing** for suppliers and expenses; TDS exists only for salaries (b/payroll.py:71, b/pay_returns.py). The account "Income tax (TDS) to deposit" exists (b/accounts.py:75).

## Worth building

Ranked. "API" = needs a paid GST API.

| # | What is missing | Rule | Size | API | Where |
|---|---|---|---|---|---|
| 1 | Purchases from a supplier without GSTIN give input credit | Refuse GST above 0 on a line when a regular shop's supplier has no GSTIN; default the rate to 0; list old ones | S | No | b/purchases.py `add_purchase`; f/pages/Purchases.tsx `add`; b/reports.py `purchases` |
| 2 | IGST not chosen for an out-of-state GSTIN customer at the counter | On picking a customer, place = first two GSTIN digits if not the shop's; still changeable. Server flags a GSTIN whose state differs from the place | S | No | f/pages/Counter.tsx:456, 587; b/sales.py:299 |
| 3 | GSTR-3B credit does not follow the 2B match | For a month with a 2B file: 4(A)(5) = net "claim" tax of that month; show entered but not on portal, and still to check, beside it. Warn on unmatched bills near 30 November after their year | M | No | b/insights.py `gstr3b`; b/gstr2b.py; f/pages/Insights.tsx |
| 4 | GSTIN check digit | Base-36 rule in B1, on server and in forms. Not for transporter IDs | S | No | b/fields.py `Gstin`; test GSTINs |
| 5 | Supplier due dates | "Pay within days" for suppliers; reuse overdue sums; "to pay this week" on Today | S | No | b/parties.py `NewParty`; b/dues.py; f/pages/Parties.tsx |
| 6 | Bill compared with order, delivery and last price | On saving, warn: more than ordered, not ordered, more or less than came, rate differs from the order or last cost. Never block | M | No | b/purchases.py, b/receipts.py; f/pages/Purchases.tsx |
| 7 | E-way bills forgotten; none for transfers | List bills at or over a limit (₹50,000, own limit inside the state) without a number. File for transfers as delivery challan. Same PIN: 0 km becomes 1 | M | No | b/einvoice.py; b/transfers.py; f/pages/Government.tsx |
| 8 | E-invoices for bills without GST; no age warning | Leave out bills with no taxed line. "From" date setting. Warn as 30 days approach | S | No | b/einvoice.py:126-137, 219; f/pages/Government.tsx |
| 9 | Chasing GST from suppliers | WhatsApp message listing that supplier's unreported bills; show that GST before paying | S | No | f/pages/GstMatch.tsx; f/pages/Parties.tsx |
| 10 | Better 2B matching | Drop the financial year from numbers; show same number with other amounts as "differs"; suggest by PAN and allow it by hand | S | No | b/gstr2b.py `plain`, `match`, `choose` |
| 11 | HSN and rate checks | Only 4, 6 or 8 digits; setting for the minimum (4 or 6); warn on a rate outside the notified list | S | No | b/items.py; b/gstr1.py `look_at` |
| 12 | Self-invoice for reverse charge | Number and print it when the supplier has no GSTIN; GSTR-1 table 13 kind 2; e-invoice only for shops that need it, from 01.01.2027 per their source | M | No for paper; e-invoice provider | b/money.py; b/gstr1.py; f/printing.tsx |
| 13 | Credit reversal and table 5 | Line for 4(B) typed or proposed as exempt / total sales; purchases without GST in table 5. Formula from an accountant | M | No | b/insights.py |
| 14 | TDS on rent, contractors, goods | Yearly total per PAN; warn on crossing the limits in B25; then deduct into "TDS to deposit" | M (warn) / L (deduct) | No | b/money.py; b/purchases.py |
| 15 | PIN code against state, same GSTIN twice | First three digits in the state's range; warn, not refuse | S | No | b/fields.py; b/parties.py |
| 16 | Ask several suppliers for a price | One list to several suppliers by WhatsApp, type answers, order from the cheapest | M | No | new, beside b/orders.py |
| 17 | GSTIN lookup, IMS and 2B download | Name and status by GSTIN; accept and reject sent to the portal | L | **Yes** | b/gstn.py |

Not worth it: scorecards, forced order or receipt before a bill, supplier holds, bill of entry, ISD, SEZ, ITC-04, table 14 until a shop sells on a marketplace.

## Looks wrong in our code

1. **Credit without a GSTIN** (b/purchases.py:126-128, 164; b/reports.py:236-241; b/insights.py:156; migration 0010 `docs.taxed`). A regular shop enters a local supplier without GSTIN. The item's 18% is filled in, saved, taken out of cost, posted to "CGST on purchases" and claimed in GSTR-3B 4(A)(5). The 2B page never lists it, because b/gstr2b.py:244 leaves out bills without GSTIN.
2. **CGST and SGST instead of IGST** (f/pages/Counter.tsx:456, 587). See B5. b/sales.py:299 cannot notice.
3. **E-invoice file includes bills with no GST at all** (b/einvoice.py:126-137). See B8.
4. **Unit "MT" is reported as metres** (b/gstr1.py:22). Traders of cement, steel or grain write MT for metric tonnes, code MTS. It reaches the HSN table, e-invoices and e-way bills.
5. **Exempt goods are reported as nil-rated** (b/gstr1.py:125). Same total, wrong column.
6. **CMP-08 taxes all sales** (b/insights.py:193-199). Law, not in their code: traders under composition pay on taxable sales only, so a grocer selling exempt grain would overpay. Ask an accountant.
