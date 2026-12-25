# Selling, point of sale, pricing and customers: ERPNext compared with RetailersWish

ERPNext at commit 6d82557. ERPNext paths are under `erpnext/erpnext/`. Ours are under `backend/app/` or `frontend/src/`, working tree of 25 Dec 2026.
Everything here comes from reading code. Nothing was run. "Missing" was checked with several synonyms in the backend and the frontend.

## Features

### 1. Credit limit
- Limit comes from the customer, else the customer group, else the company; 0 means no limit (selling/doctype/customer/customer.py:1012).
- What counts as owed: ledger balance + unbilled part of open sales orders + unbilled deliveries (customer.py:851, 960).
- Checked when an order and when an invoice is submitted; a customer can be exempted at the order stage and is then checked at the invoice (sales_order.py:668, sales_invoice.py:741).
- Over the limit stops the document unless the user has the "credit controller" role; others can ask that role by email (customer.py:643, 708).

Ours: **partly.** Limit per customer; the counter stops, an exempt permission overrides, and offline bills are flagged (pages/Counter.tsx:218-226, sales.py:315-321). Differences: (a) no shop-wide usual limit: empty means unlimited (migrations 0007:24), so a cashier without "limits" permission can add a new customer and give unlimited credit (parties.py:121 `check_terms` passes empty); (b) open orders are not counted: `credit_left` is limit less ledger balance (sales.py:121).

### 2. Overdue limit
- Separate from the credit limit. If the overdue amount is above the customer's (or group's) allowed overdue amount, a new invoice stops; one role may bypass (customer.py:732-792). Exactly at the threshold passes.

Ours: **partly.** Any overdue amount above 0 stops new credit (Counter.tsx:226, sales.py:322-326). There is no tolerance, so ₹3 left over from rounding blocks a regular customer.

### 3. Blocked customer
- `on_hold` with an optional release date stops orders, deliveries and invoices, not quotations or returns (customer.py:636, controllers/selling_controller.py:655).

Ours: **not needed.** Credit limit 0 already means cash only, and "In use" hides a customer (pages/Parties.tsx).

### 4. Price rules and slabs
- A rule applies to items, groups, brands or the whole bill, for a customer, group, price list, warehouse and dates (accounts/doctype/pricing_rule/pricing_rule.py:187).
- Has a minimum and maximum quantity and amount (pricing_rule/utils.py:436). A promotional scheme is one name with many slabs, and overlapping slabs are refused (promotional_scheme.py:307).
- "Mixed conditions" adds up the quantity over all chosen items (utils.py:497).
- Highest priority wins; two equal rules are an error for the cashier (utils.py:319). Several rules can stack if all allow it.

Ours: **partly.** Six kinds: percent, price, buy and get, combo, percent or amount off a bill; by item, category, brand, all; by member level, code and dates; best one chosen automatically without conflicts (offers.py:33-75, 223). Better than ERPNext for a shop. Missing: a minimum quantity on item offers. The only quantity break is one wholesale price at one quantity (items.py:58). "6 or more 5% off, 12 or more 8%" is not possible, singly or mixed over a brand.

### 5. Free goods
- Free item can be the same or another item, once or for every N, with "round down" and "start counting after" (utils.py:852). Also free item on a bill above an amount (utils.py:641).

Ours: **partly.** Same item free, such as 10 + 1 (offers.py:167), and buy-and-get inside a chosen set. A combo can price A + B together (offers.py:199). Missing: a *different* item free for a quantity of A ("1 case soap, 1 shampoo free") and a gift above a bill amount.

### 6. Turnover schemes
- `is_cumulative` adds earlier sales in the rule's period to today's quantity and amount; needs both dates (pricing_rule.py:391, utils.py:563-625).

Ours: **missing.** (searched turnover, cumulative, reward, yearly, scheme, slab). Sales by customer for a period exist (reports.py:87) so the figure is there, the discount and its record are not.

### 7. "Buy a little more" hint
- A rule may carry a percentage. When quantity or amount is short of the minimum by no more than that, the user sees what to add (utils.py:398).

Ours: **missing.** `best_offers` only returns what applies (frontend offers.ts:99-137); the counter shows nothing near a threshold.

### 8. Coupon codes
- Code unique, dates, maximum use; "gift card" type is for one customer and one use (coupon_code.py:49, utils.py:958).
- Use is counted on submit and given back on cancel; a return does not give it back or use it again (utils.py:971, sales_invoice.py:1434).

Ours: **have** (offers.py:42, 293; frontend offers.ts:40), with a flag when a device without internet goes over. Differs: no limit per customer, and no coupon for one named customer.

### 9. Loyalty
- Tiers by total spent, each with its own earning rate; the lowest must start at 0; tier is recalculated on each invoice (loyalty_program.py:44, 91; sales_invoice/services/loyalty.py:130).
- Points expire N days after the invoice; the oldest are used first; used points point at the entry they came from (services/loyalty.py:21, 90).
- Redeeming more than the balance or the bill is refused (loyalty_program.py:192).
- On a return the earned points are rebuilt for what was kept. If they were already spent, the return is refused (services/loyalty.py:63).

Ours: **partly.** Earn, use, take back in proportion (loyalty.py:57, 71). Ours lets a return go through and the balance go negative, which is better at a counter. Missing: expiry, moving up a member level by spending (levels are bought or set by hand, members.py:87), a different earning rate per level, a least number of points to use.

### 10. Selling below cost, and discount per item
- Optional: sale stops when the net rate is below the last purchase rate or valuation, except free items and returns (selling_controller.py:426).
- Item has its own largest discount; a line above it stops, and a price rule above it cannot be saved (selling_controller.py:398, pricing_rule.py:367).

Ours: **partly.** Below cost is tagged to people who may see cost and flagged for the owner (sales.py:242, 309; Counter.tsx:411). A cashier who may not see cost gets no warning (items.py:122). One discount limit for the shop (staff.py:65). Missing: a limit per item.

### 11. Who may approve
- Rules by total, average discount, customer, item or item group discount, for a user or role, with an approving user or role; user rules beat role rules beat general ones (authorization_control.py:127-250). Approver may not be the same person or role (authorization_rule.py).

Ours: **partly.** One percentage plus one "above the limit" permission (Counter.tsx:200). Missing: a different percentage per role (cashier 2%, manager 10%, owner any).

### 12. Point of sale
- Must have an open session before billing; one per profile and per cashier (pos_opening_entry.py:85-100).
- Closing must contain every bill of that cashier in the period (pos_closing_entry.py:219).
- Stock is checked when submitting, bundles by their parts, less what others have reserved (pos_invoice.py:425-498).
- Rate and discount can each be made editable (pos_profile: allow_rate_change, allow_discount_change).
- Customer panel shows the last 20 bills (selling/page/point_of_sale/point_of_sale.py:731).
- Small change kept by the shop or extra given goes to its own account; only on cash bills, never more than the change (sales_invoice.py:1128).

Ours: **mostly have, and works offline** (Counter.tsx; shifts.py with blind counting is stricter than ERPNext's closing).
Missing:
- *Not enough stock*: a tag appears only for a chosen batch or held goods (Counter.tsx:207-211); other items sell below zero with no warning and no flag (`things_to_check`, sales.py:249-335, has none). The search list does not show stock either (ui.tsx Finder).
- *Typing a price*: a counter line shows its price as text (Counter.tsx cart row); only a discount can be typed. Goods without a fixed price, or labour charges, need a repair slip or an item edit.
- *Customer's earlier bills* at the counter: only for salespeople on a beat (field.py:158, without the price). 
- *Kept change*: `settleUp` only gives change back. Low value.

### 13. Quotations
- Default number of valid days (quotation.py:203). A daily job marks expired ones (quotation.py:625). An order from an expired quotation is refused unless a setting allows it (quotation/mapper.py:41).
- Lost with reasons and competitor (quotation.py declare_enquiry_lost); revisions "-R1" with one active (quotation.py:149); alternative items (quotation.py:271).

Ours: **partly.** Quotation with "valid until", print, WhatsApp, bill from it (sale_orders.py). The date is only shown (pages/SaleOrders.tsx:148). "Make the bill" uses the old price after that day with no warning, and agreed prices are exempt from the price flag (sales.py:262-290). No reason when closing. Revisions and alternatives: not needed.

### 14. Customer orders
- Delivered and billed are tracked per order *line* (sales_order.py:425). Partial billing, closing an order or one line, reservation of stock.
- A setting decides whether a return reserves the goods for the order again (selling_settings: dont_reserve_sales_order_qty_on_sales_return).
- Rate must stay the same from order to invoice, by setting (sales_order.py:532). The customer's own order number cannot be used twice unless allowed (sales_order.py:329).

Ours: **have**: advance, hold, partial bills, closing with refund, many orders billed at once (sale_orders.py, SaleOrders.tsx:18). Differs: billed quantity is counted per *item*, not per line, and a return opens the order again (see Bugs 1 and 2). Missing: the customer's own order number (only a free note).

### 15. Product bundle
- Parent is not stocked; no nesting; versions, one active (product_bundle.py:129-180). Price may be the sum of the parts.

Ours: **have** (recipes.py:1, 47-90): kits, no nesting, returns bring parts back.

### 16. Commission and targets
- Rate is copied to each invoice; several people share a sale, must add to 100% (selling_controller.py:284-360).
- Items can be excluded from commission (selling_controller.py:276).
- Targets per person and item group, in quantity or amount, spread over months (item_group_wise_sales_target_variance.py).

Ours: **partly.** One person per bill, returns come off (salespeople.py:81), monthly target in rupees (follow_up.py:71). Differs: commission uses *today's* rate for old months, as its own comment says, so changing a rate changes a paid month. Missing: excluding items, targets by brand or category. Sharing a sale: not needed.

### 17. Late payment (dunning)
- For overdue invoices or instalments: fixed fee + outstanding × yearly rate / 365 × days late (dunning.py:286). Interest already paid with an earlier dunning is not asked again (dunning.py:298). Level goes up each time, and letter text per level and language (dunning.py:356, 474). Resolves when paid.

Ours: **partly.** WhatsApp reminders every N days (automatic.py:75), dues by age (dues.py:42), instalment interest with GST by debit note (instalments.py:61). Missing: interest or a fee for paying late on ordinary bills.

### 18. Taking less than what is due
- A payment can carry deductions to an account (accounts/doctype/payment_entry/payment_entry.py:1168, 1413), and terms can give a discount for paying by a day (payment_entry.py:3712). POS has a write-off limit (pos_profile.py:174).

Ours: **missing** (searched write off, bad debt, waive, kasar, settle, forgive). A customer payment is only an amount (parties.py:78, 238). The journal may not touch customer dues (accounts.py:63, last value False). The only way is a credit note against one bill, line by line (notes.py), which also lowers GST and is impossible for an opening balance. So ₹10,230 settled for ₹10,200 leaves ₹30 due for ever, and then rule 2 blocks the customer.

### 19. Subscriptions
- Plans by day, week, month, year; bill at the start or end; days before; stops when an invoice is unpaid unless allowed; prorated on cancel; catches up at most one cycle (subscription.py:670-728, 1008; subscription_plan.py).

Ours: **partly.** Daily goods by weekday with pauses, billed when asked (rounds.py), paid memberships (members.py:87). Missing: a fixed charge per month, such as water-can rent, cable, tiffin or a service contract. Only expenses repeat monthly (money.py:155).

### 20. Warranty and maintenance
- Claim says under warranty, under service contract, or out of it, on the complaint date (support/doctype/warranty_claim/warranty_claim.py:73). Warns when the serial number was sold to somebody else (warranty_claim.py:100).
- Schedule spreads N visits between two dates, moves them off holidays, sets the contract end on the serial number (maintenance_schedule.py:63, 175, 346).

Ours: **partly.** Warranty by serial number (serials.py:133) and repair slips (workshop.py). The slip has a serial number box that checks nothing (pages/Services.tsx WorkForm). Missing: warranty state on the slip, "sent to the company" step, yearly service contracts with visits.

### 21. Items for one customer, frequently ordered
- Restrict a customer to items, groups or brands; hints with what they order most (party_specific_item.py:48, 84).

Ours: restriction **not needed**. Ordering again: only on beats (field.py:158).

### 22. Returns
- Against an invoice or free-standing; serial numbers must be from the original (pos_invoice.py:528-564).

Ours: **have**, with previews, store credit, replacement and the GST cut-off (sales.py:614, documents.py:229, notes.py:54). Bills are found by number, or by customer name on the Bills page (sales.py:505). Not by phone, item or serial number, which matters when the bill is lost.

### 23. Reports
- Inactive customers, new and repeat customers by month, item history per customer, gross profit by customer or salesperson, orders still to deliver by item.

Ours: customers who stay away **have** (members.py:115); goods that do not sell **have** (insights.py:69); sales by customer **have** (reports.py:71). Missing: profit by customer, salesperson or beat (reports.py:112 allows day, item, category, brand, style); what one customer bought; new and repeat customers; ordered goods by item, except held ones in purchase suggestions (orders.py:75).

### 24. Email digest
- Daily, weekly or monthly, with many figures (setup/doctype/email_digest/email_digest.py:112).

Ours: **have** daily (automatic.py:128). Weekly: not needed.

### 25. CRM, support tickets, SLA, appointments, sales partners, proforma documents, SMS centre
- Leads, opportunities, contracts, service levels, booking slots.

Ours: **not needed** for this market. An order prints or goes by WhatsApp, which serves as a proforma.

## Worth building

| # | What is missing | Rule | Size | Where |
|---|---|---|---|---|
| 1 | Settling dues for less | Payment takes an optional "let go" amount with a reason. Ledger: payment + let-go entry; books: new expense "Discounts and dues let go"; no GST change. Up to a shop limit for everyone, above it needs `customers.limits.edit`. Cancelling the payment brings back both. Same for suppliers (income) | M | parties.py add_payment and reverse_payment, party_entries kinds, `postings` view, accounts.py BUILT_IN, Parties.tsx PaymentForm |
| 2 | Warning when stock is not enough | Tag on the line when quantity + free is more than stock (kits by parts, all lines of the item together). Setting: warn or stop. Server flag for offline bills | S | Counter.tsx by `heldBack`, sales.py things_to_check |
| 3 | Usual credit limit, and a small overdue tolerance | Shop setting used when a customer's limit is empty; "no limit" becomes an explicit choice. Overdue blocks only above the tolerance | S | businesses, sales.py:120, 315-326, field.py, Counter.tsx stop, SaleOrders.tsx billOrders |
| 4 | Quantity slabs on item offers | `least` quantity on percent and price offers, counted over all lines in the scope. Best offer still wins, so slabs are several offers | M | offers.py best_offers, offers.ts, shared/offer_cases.json, Offers.tsx |
| 5 | Expired quotations | After the valid day: state "expired"; billing asks "today's prices" or, with discount permission, the old ones | S | sale_orders.py LISTING, SaleOrders.tsx toCounter |
| 6 | Price typed at the counter | Item setting "ask for the price". Counter asks; never above MRP; no price flag for such items | S | items.py, Counter.tsx put, cart.ts `agreed`, sales.py:287 |
| 7 | Commission kept as it was | Store the rate on the bill when saved; reports use it; returns use the original's. Optional "no commission" on an item | S | documents, sales.py save_bill, salespeople.py:81 |
| 8 | Another item free | Offer "buy N of A, get M of B", and "gift on bills from ₹X". Works when B is on the bill: takes B's price off. Counter says "add B, it is free" | M | offers.py `_group`, offers.ts, shared cases |
| 9 | Customer's history at the counter | Last bills and the last price of each item; "put the last bill on again" | M | new route beside field.py:158, Counter.tsx customer box |
| 10 | Largest discount per item and per role | Item percentage (0 for milk) beats the shop's; role percentage replaces the single limit | S | items.py, staff.py roles, Counter.tsx overLimit, sales.py:305 |
| 11 | Points that expire; levels by spending | Shop sets days; oldest used first; nightly entry "expired". A level can need ₹X in 12 months and is given by itself, never taking a paid one away | M | loyalty.py, members.py, jobs.py |
| 12 | Monthly charges and service contracts | Customer, item, price, every N months, next day, end. Shows in "Make bills". Contract adds visits spread between the dates | M | rounds.py, Services.tsx |
| 13 | Turnover discount for retailers | Period, brand or category, slabs. Report who reached what; one click makes store credit or a credit note | M | follow_up.py beside targets, vouchers.py |
| 14 | Interest on late dues | Shop rate a year and free days. Outstanding × rate / 365 × days since last charged, by debit note with the goods' GST. Always asked, never automatic | M | instalments.py change_interest, dues.py |
| 15 | Warranty on repair slips | Serial number shows sold when, to whom, warranty state; state "sent to the company" | S | workshop.py, serials.py find_serial, Services.tsx |
| 16 | Profit by customer, salesperson, beat | Same sums, other grouping | S | reports.py:112, Reports.tsx |
| 17 | Find a lost bill | Search by phone, serial number or item | S | sales.py bills, Bills.tsx |
| 18 | Hint near an offer | "₹120 more for 10% off" for bill offers, one more piece for buy-and-get | S | offers.ts, Counter.tsx |
| 19 | Customer's order number | On order and bill, printed, warning when used before for this customer | S | sale_orders.py, sales.py Bill, printing.tsx |
| 20 | Open orders in the credit check | Subtract open orders' unbilled value when *taking* an order; warn only | S | sale_orders.py save_order, field.py |

## Bugs noticed in our code (from reading, not run)

1. **One item on two order lines is counted as billed twice.** sale_orders.py:51-57 (`LINES`) sums everything billed of the item for each line; stock.py:43-51 (`HELD`) does the same. Such orders are normal: `keyOf` splits lines by batch (cart.ts:14) and OrderForm sends each line (SaleOrders.tsx:192). Order 5 + 5 of a tablet from two batches, bill 5: both lines show 5 billed, state is "billed", the held 5 are released, the rest cannot be billed. "Make the bill" also gives two counter lines with the same key, so changing or removing one changes both.
2. **A return opens a finished order again.** The same sum subtracts returns, so the order becomes "partly" or "open", holds stock again if it was held, and is picked by "Choose all open orders" (SaleOrders.tsx:73, 81), which bills the returned goods again on credit.
3. **Points turn into cash.** Returning a bill paid with points refunds the full total as money (sales.py:614, notes.py:59) and does not give points back (loyalty.py:71 ignores "used"). If any part was paid in cash, the screen suggests cash for the whole refund (Bills.tsx:145).
4. **Returning a membership keeps it.** members.py:87 `join` only adds; add_return (sales.py:614) never touches `level_id` or `member_until`.
5. **New customers have unlimited credit**, also when added by a cashier without the limits permission (parties.py:121, 193, Counter.tsx:223).
6. **Repair and online bills are flagged for no reason.** Their agreed price is sent without an order (Services.tsx:112, Online.tsx:79), and sales.py:258-290 only accepts prices of a sale order, so any changed price gives "Price differs from the item list".
