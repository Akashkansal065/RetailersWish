# Stock: ERPNext compared with RetailersWish

ERPNext paths are under `erpnext/erpnext/`, ours under `backend/app/` unless noted.
Rules are described in our own words. ERPNext is GPL, so do not copy its code.
Our working tree was being edited during this study. Line numbers for our files are from 25 Dec 2026, about 01:57.

## Features

### 1. Average cost (moving average) and other valuation methods
- Methods: FIFO, moving average, LIFO, standard cost (`stock/doctype/stock_settings/stock_settings.py:78`). The method is locked once movements exist (`:191-223`); an item may still go from FIFO to moving average (`stock/doctype/item/item.py:1278-1280`).
- Moving average, goods in: when stock was at or below 0, the new rate is the incoming rate. Otherwise (old qty x old rate + in qty x in rate) / new qty (`stock/stock_ledger.py:2549-2558`).
- Goods out at a set rate, such as a purchase return, take their own value out, but never more than the stock value, so the average cannot fall below 0 (`stock_ledger.py:2560-2569`).
- With no rate it falls back to the last movement, then the item, then a buying price, else it refuses (`stock_ledger.py:3183-3227`).
- The rate is kept per item and warehouse, and by default per batch (`stock/doctype/batch/batch.py:211-223`).

Ours: **have** moving average, per item for the whole business (`stock.py:116-147`). Differences: no per-batch cost (a chemist's batches bought at different rates share one average), and when a return would make the average negative we leave the average alone instead of stopping at 0. FIFO/LIFO/standard cost: not needed.

### 2. Negative stock
- Refused when balance + movement - reserved stock < 0 (`stock_ledger.py:2015-2029`), also when a back-dated entry would make a later balance negative (`:3522-3569`).
- A setting for the shop or for one item allows it (`:3665-3670`). The setting cannot be on together with reservations (`stock_settings.py:248-268`).

Ours: **have, on purpose different.** A counter sells offline, so a sale never stops; stock below zero is tagged (`frontend/src/pages/Stock.tsx`). Production and repacking do refuse (`recipes.py:163-168`, `repacks.py:56-61`). A transfer does not: the server never compares with stock (`transfers.py:85-134`) and the screen only shows a tag "More than in stock".

### 3. Back-dated entries, reposting and frozen stock
- A back-dated entry re-values every later movement in a background job (`controllers/stock_controller.py:727`, `stock_ledger.py:451`).
- Nothing may be posted on or before the frozen date except by one role (`stock/doctype/stock_ledger_entry/stock_ledger_entry.py:488-497`). A separate role may back-date before the last movement of that item (`:423-463`).

Ours: **not needed.** Purchases and corrections are always entered now (`purchases.py:148`), only offline bills carry an earlier time. Months can be locked, and a late supplier bill counts from today (`purchases.py:167`). So there is nothing to re-value.

### 4. Reports: stock on a day, and opening / in / out / closing
- Stock Balance: per item and warehouse, everything before the first day is opening; movements in the period are split into in and out by sign, with quantity and value; closing = opening + in - out (`stock/report/stock_balance/stock_balance.py:550-569`).
- Stock Analytics gives the same by week, month, quarter or year (`stock/report/stock_analytics/stock_analytics.py:79-226`).

Ours: **missing** per item. Only one total for a past day exists, inside profit and loss (`accounts.py:136-158`). `/api/stock` has no date (`items.py:458`). Movements list only the last 500 (`items.py:543-556`, `frontend/src/pages/Stock.tsx:119`).

### 5. Stock ageing
- Builds first-in-first-out layers from the movements, then puts quantity and value in 0-30, 31-60, 61-90 and older; also average, oldest and newest age (`stock/report/stock_ageing/stock_ageing.py:56-58, 107-175`).

Ours: **partly.** Slow stock lists goods nobody bought or used for N days, with value (`insights.py:68-90`). It says nothing of old layers of an item that still sells.

### 6. Consumption and losses
- Item-wise consumption: quantity and value that left by sale, and separately by any other way (`stock/report/item_wise_consumption/item_wise_consumption.py:35-61`).
- Each stock entry has a type and purpose, such as Material Issue, so losses can be separated.

Ours: **partly.** Corrections take a reason: Stock count, Damaged, Expired, Lost or stolen, Used in the shop, Other (`frontend/src/pages/Stock.tsx:67`), stored as text at the start of the note. One total of all corrections per store is in the store report (`reports.py:144-145`). No list by reason, item or value.

### 7. Reorder levels and automatic requests
- Daily: when projected quantity <= level, raise a request for the reorder quantity; if that still does not lift it above the level, add the shortfall (`stock/reorder_item.py:71-88`). Rounded up in the purchase unit, needed by today + lead days (`:270-296`). Type can be Purchase, Transfer, Issue or Manufacture (`:39`). Off unless `auto_indent` is on (`:34`).
- Projected = in stock + ordered + requested + planned - reserved (`stock/doctype/bin/bin.py:100-110`).
- A variant without a level uses its template's (`reorder_item.py:160-182`).
- Recommended level = average daily outgoing x lead days + safety stock, where outgoing counts sales and materials used, not stock counts (`stock/report/itemwise_recommended_reorder_level/itemwise_recommended_reorder_level.py:33-35, 104-141`).

Ours: **have**, better suited to a shop: speed of the last 30 days, lead days, smallest order, held goods, goods coming, level per store, and goods used in recipes and repacking (`orders.py:73-116`, `items.py:484`). Differences: does not round up to a full case (`orders.py:115` ignores `case_size`), and does not say that another store has a surplus.

### 8. Units and cases
- Any number of units per item with a factor above 0 (`item.py:512-527, 1148-1154`); separate default units for buying and selling; prices, barcodes and requests can be per unit.
- Whole-number units refuse fractions (`reorder_item.py:279-282`, `controllers/stock_controller.py`).
- The stock unit cannot change after movements or open orders (`item.py:1653-1689`).

Ours: **partly.** One unit, plus loose tablets (`pack`), units in a case (`items.py:72`), and barcodes that stand for several, such as 12 for a case (`items.py:281-309`). "+1 case" exists at the counter (`frontend/src/pages/Counter.tsx:423`) and for field orders (`Field.tsx:196`). Missing: a supplier bill or purchase order cannot be typed as "5 cases at 1200 a case" (no `case_size` in `Purchases.tsx`, `Orders.tsx`, `Receipts.tsx`). Changing the unit of an item with stock is not stopped (`items.py:161-169`).

### 9. Settings that lock once an item has moved
- Serial numbers, batches, stock item or not, and valuation cannot change when submitted documents exist (`item.py:1253-1297`). Turning stock off is also refused with open orders or reservations (`:1299-1341`).

Ours: **missing.** `edit_one` saves any of `is_service`, `tracks_batches`, `tracks_serials`, `unit`, `pack` (`items.py:161-169`); no database rule stops it. Only making a kit checks for stock (`recipes.py:74-78`).

### 10. Variants (sizes and colours)
- Values must come from a list, or a numeric range with steps (`controllers/item_variant.py:118-174`). Creates every combination, under 600, and skips those that exist (`:401-445`). Chosen fields are copied from template to variant (`:503-536`). A template cannot hold stock (`stock_ledger_entry.py:369-373`).

Ours: **have.** Styles with size and colour, many at once, changed together (`items.py:210-255`).

### 11. Barcodes and scanning
- Unique over all items; check digit validated by type (`item.py:618-652`). One scan box finds an item barcode with its unit, a serial number, a batch or a warehouse (`stock/utils.py:814-874`).

Ours: **have**: extra barcodes with quantity, own EAN-13 codes, weighing-scale codes, serial numbers. Scanning a batch number finds nothing, but Indian packs rarely carry it as a barcode: not needed.

### 12. Item prices
- Price per list, unit, customer or supplier, batch, and valid from / to; an exact double is refused (`stock/doctype/item_price/item_price.py:46-121`).

Ours: **partly**: price lists, wholesale price, price and MRP per batch (`price_lists.py`, `stock.py:312`). No price that starts on a future date. A purchase can change the price at once, and per batch, which covers most MRP changes.

### 13. Opening stock
- Opening stock needs a rate (`item.py:380-386`), and creates a batch when the item has batches (`:375-378, 2149-2179`). A reconciliation of type Opening Stock takes batch and serial rows, and is refused for goods that already moved (`stock/doctype/stock_reconciliation/stock_reconciliation.py:1371-1393`).

Ours: **partly.** Opening quantity and cost by form or Excel (`items.py:77, 177-187, 342-357`). **No batch or expiry**: it goes in with no batch (`items.py:187`), although import turns batches on for medical stores. New batches are made only from supplier bills, goods without a bill, repacking and production (`batch_for` has no other callers), and a correction needs a batch that already exists.

### 14. Batches and expiry
- Expiry is required when the item has expiry dates; if blank it is made date + shelf life in days, else refused (`batch.py:243-259`). Batch numbers can be made automatically (`:131-155`).
- Movements of batch goods without a batch are refused (`stock_ledger_entry.py:378-380`).
- Automatic picking skips expired and disabled batches, by first in, last in or expiry (`stock/serial_batch_bundle/availability/batches.py:273-311`).
- An expired batch is refused in sales, manufacture and repacking, but allowed for issue, transfer and returns; a disabled batch is refused in all outward documents (`stock/services/serial_batch_validation_service.py:115-181`).
- A batch can be split; the new one copies the dates and names its parent (`batch.py:358-420`).

Ours: **partly.** Have: first to expire first (`stock.py:198-234`), expired refused at the counter (`Counter.tsx:229-233`), expiry list, take expired off stock, send back, claims. Differs:
- No shelf life, and no automatic batch number. What is made or repacked may be saved without a batch (`recipes.py:170`, `repacks.py:63`).
- Production, repacking and transfers use expired goods without a word when no others are left, because expired only sorts last (`stock.py:221`) and the check counts all stock (`recipes.py:163-168`).
- A batch cannot be stopped from sale (`stock.py:312-316` edits number, expiry and prices only).

### 15. Recall and tracing
- Traces forward from a batch through manufacture and repacking into the goods made from it, and on to customers; and backward from goods to materials and suppliers (`stock/report/serial_no_and_batch_traceability/serial_no_and_batch_traceability.py:259-310, 483-560`).

Ours: **partly.** Who bought a batch, with phone, less returns (`stock.py:296`). It does not follow a batch that was repacked or used in production: only sales are read (`m.kind IN ('sale', 'sale_return')`), and `stock_moves` has no link to the production, only a note.

### 16. Serial numbers and warranty
- A number must be in stock in that warehouse to leave, and may not be typed as available by hand (`stock/doctype/serial_no/serial_no.py:87-108`). Status: under warranty, out of warranty, under or out of a service contract (AMC), refreshed daily (`:178-211`).

Ours: **have**: numbers on purchase, sale and return, history and warranty end (`serials.py`). Difference: no service contract (AMC) end date. Workshop covers repairs.

### 17. Corrections, counts and reconciliation
- Sets quantity, rate or both per item, warehouse **and batch or serial** (`stock_reconciliation.py:880-931, 984-992`). Negative values and doubles refused; unchanged rows dropped (`:769-859`).
- Refused while the goods are reserved (`:1010-1048`). Can be cancelled (`:239`).

Ours: **have** for items, better for a shop: several people, offline scans, sales during the count are allowed for (`counts.py`). Difference: a count is per item only (`counts.py:118-121`), so for batch goods a shortage comes off the first batch to expire and a surplus goes in without a batch (`stock.py:214-215`). A single correction can name a batch (`items.py:502`).

### 18. Goods before their bill (purchase receipt)
- Supplier, order, accepted and rejected quantities; future dates refused (`stock/doctype/purchase_receipt/purchase_receipt.py:281-307`). Goods come into stock once, and the bill settles the difference in rate on the receipt instead of moving stock again (`:453`).
- Receiving more than ordered is refused above an allowance %, set for the shop or item, unless one role allows it with a warning (`controllers/status_updater.py:552-596`).
- Cancelling puts order quantities back (`purchase_receipt.py:406-428`).

Ours: **have** (`receipts.py`). Differences: we take the goods out and in again, which moves the average (see the bugs in the report); no warning for more than was ordered.

### 19. Freight in the cost (landed cost)
- Charges on several receipts together, or on a Manufacture or Repack entry (`stock/doctype/landed_cost_voucher/landed_cost_voucher.py:143-192`).
- Shared by quantity, amount or by hand; refuses when the basis is 0; the rest from rounding goes on a row (`:351-382`).
- Freight claimed from one transporter bill may not exceed that bill (`:513-532`).
- Cancelling takes the charge out again (`:478-481`). Later movements are re-valued.

Ours: **have**: on the same bill or later, by value or quantity (`purchases.py:183-241`). Differences: a wrong charge cannot be undone (`purchase_charges` is add only, amount > 0); one bill at a time; not linked to the expense.

### 20. Reserving goods for orders
- Reserved quantity <= the smaller of (in stock - reserved) and (ordered - delivered - reserved) (`stock/doctype/stock_reservation_entry/stock_reservation_entry.py:697-779, 924-980`). Per batch or serial. Others are stopped from taking reserved goods (`stock_ledger.py:2015, 3648-3662`). Can reserve by itself when goods arrive.

Ours: **have**, simpler: `hold` on an order, parts of kits included (`stock.py:43-56`), shown in stock and at the counter, flagged when broken (`sales.py:338-352`), counted in what to order. An order can hold more than is in stock, which then counts as needed: good for a shop.

### 21. Picking list
- Combines several orders, finds place, batch and serial, leaves out expired and reserved goods (`stock/doctype/pick_list/pick_list.py:757-911, 474-503`), and limits picking over the order to an allowance (`:757-777`).

Ours: **partly.** A loading sheet by rack, batch and cases, made from bills, not orders (`trips.py:63-123`). Bulk billing of orders skips an order when goods are short and says why (`frontend/src/pages/SaleOrders.tsx:30-60`). Good enough for a small distributor.

### 22. Delivery note, packing slip, shipment, delivery trip
- Delivery note before the invoice, credit limit check on it (`stock/doctype/delivery_note/delivery_note.py:549-653`). Packing slip: package numbers may not overlap, packed <= delivered (`stock/doctype/packing_slip/packing_slip.py:95-206`). Trip: active driver, valid licence, one note on one trip, status from visited stops (`stock/doctype/delivery_trip/delivery_trip.py:121-187`), route from Google Maps.

Ours: **have** trips, deliveries and money at the door (`trips.py`, `deliveries.py`); a bill is made at once. Packing slip, shipment, route planning: not needed.

### 23. Transfers and requests between stores
- Sending through a transit warehouse and receiving later (`stock/doctype/stock_entry/stock_entry.py:2542-2600`). More than requested is refused above an allowance (`stock/doctype/material_request/material_request.py:499-533`).

Ours: **have**: on the way, short arrival, cancel, requests with partly sent (`transfers.py`, `stock_requests.py`). Difference: the batch cannot be chosen; the first to expire goes.

### 24. Quality inspection, putaway rules, inventory dimensions
- Inspection: readings between min and max or by formula, any failure rejects, stop or warn (`stock/doctype/quality_inspection/quality_inspection.py:387-499`, `stock/services/quality_inspection_service.py:84-170`). Putaway: capacity and priority per warehouse (`stock/doctype/putaway_rule/putaway_rule.py:50-127`). Dimensions: extra fields on the ledger that may not go below 0 (`stock_ledger_entry.py:121-219`).

Ours: **not needed** for this size. A rack name per item exists (`items.py`).

### 25. Alternative items
- One-way or two-way pairs; both must be stock items; different batch or serial settings warn (`stock/doctype/item_alternative/item_alternative.py:31-112`). Used to replace a material in production (`stock_entry.py:2751`).

Ours: **have** where it matters: same salt at the counter, cheapest first, with stock and rack (`frontend/src/pages/Medical.tsx:65`). In production, the "Make it" form lets quantities change and parts be removed, but not a different part added (`frontend/src/pages/Recipes.tsx`, `MakeForm`), although the server accepts other parts (`recipes.py:147`).

### 26. Recipes and production
- Materials > 0, no disabled items (`manufacturing/doctype/bom/bom.py:1047-1083`); loops refused (`:1085-1118`). Total = materials + operating cost - by-products (`manufacturing/doctype/bom/services/costing.py:147-167`).
- By-products and scrap: valued by their own rate or by hand and taken off the main product, or a % of the cost; may not cost more than the materials (`costing.py:315-357`, `bom.py:619-650`).
- Main product rate = (materials used - by-products) / quantity made (`stock_entry.py:1234-1251`). Other costs, such as labour and gas, are added by value of the goods made (`:1318-1384`).
- Process loss % on the recipe; loss = planned - made; making more than planned is refused (`stock_entry.py:2179-2206`, `bom.py:1395-1418`).
- Cancelling reverses every movement and cost (`stock_entry.py:583-621`). Goods can also be taken apart (`stock/doctype/stock_entry/services/disassemble.py`).

Ours: **partly** (`recipes.py:127-182`): real quantities used, cost = parts / made, a recipe scaled to the quantity. Missing: other costs, by-products, expected loss against real loss, and **undo** (also for repacking: only list and add, `repacks.py:28-39`).

### 27. Kits (product bundles)
- Returned parts come back at the cost they left at (`controllers/sales_and_purchase_return.py:1327`).

Ours: **have** (`recipes.py:92-124`), with stock of the kit from its scarcest part (`items.py:119`). Difference: parts come back at today's average, not at the cost they left at (`documents.py`, the `Move` for kit parts has no cost), and the online page always shows a kit as available (`online.py:46`).

### 28. Returns
- Not more than was sold less earlier returns, by stock unit (`sales_and_purchase_return.py:406-487`); at the original cost (`:1226-1302`). Goods back to a supplier leave at the receipt's cost, which includes later freight.

Ours: **have** (`documents.py:204-268`). Difference: a purchase return leaves at the bill's cost without freight added later.

### 29. Selling below cost
- Optional: refuses a price below the last purchase or the average cost (`controllers/selling_controller.py:426-481`).

Ours: **have**, as a flag for the owner (`sales.py`, `below_cost`).

## Worth building

| # | What is missing | Rule to implement | Size | Where |
|---|---|---|---|---|
| 1 | Opening stock by batch and expiry. A chemist cannot enter the stock they start with, except as a false supplier bill. | Excel columns Batch, Expiry, MRP; several rows of one item allowed when batches differ; each makes a batch and an `opening` movement at the row's cost. Also "new batch" in Count or correct stock. Refuse opening rows for goods that already moved. | M | `items.py` COLUMNS, `import_rows`, `insert_item`, `correct_stock`; `Stock.tsx` |
| 2 | Undo for production, repacking and later freight. A typing mistake leaves wrong stock and a wrong cost. | Once only. Refuse when less than what was made is left. Made goods leave at the cost they came in at, parts return at the cost they left at; put the item's last cost back. For freight: take the unsold part of the charge off again. | M | `recipes.py`, `repacks.py`, `purchases.py`; production id on `stock_moves` |
| 3 | Shelf life and batch for what is made or repacked. | Item has shelf life in days. Blank expiry = day made + shelf life; blank number = made automatically (date + count). Repacked goods never expire later than the bulk batch. | S | `items.py`, `stock.batch_for`, `recipes.py`, `repacks.py` |
| 4 | Stop a batch from sale (recall, doubt about quality). | Mark with a reason. Counter, first-to-expire picking, production and transfers skip it; supplier return and write-off still allowed. Flag offline bills that sold it. | S/M | `batches` column, `stock.split`, `batches_in_stock`, `sales.things_to_check`; `Batches.tsx`, `Counter.tsx` |
| 5 | Stock on a chosen day, and opening / in / out / closing per item with value. Banks and accountants ask for it. | Closing = stock now less movements after the day; opening the same for the first day; in and out by sign; value at the average on the last movement before the day. Goods between stores shown apart. | M | `reports.py`, reuse the idea in `accounts.stock_value` |
| 6 | Count by batch. | A count line may name a batch. Compare and correct per batch; unnamed goods stay as now. | M | `counts.py`, `stock_count_entries.batch_id`, `Counts.tsx` |
| 7 | Buy in cases. | On orders, supplier bills and goods without a bill: enter cases and price per case; store units = cases x `case_size`, price / `case_size`, keeping the line total exact. Round suggestions up to full cases. | M | `Purchases.tsx`, `Orders.tsx`, `Receipts.tsx`, `orders.py:115` |
| 8 | Expired goods in production, repacking and transfers. | Refuse for production and repacking when unexpired stock is too little; warn for transfers. Count only usable batches in the stock check. | S | `recipes.produce`, `repacks.repack`, `transfers.send` |
| 9 | Losses by reason. | Store the reason as its own field; total by reason, item and month at the average cost of the movement. | S | `correct_stock`, `reports.py` |
| 10 | Lock item settings once stock exists. | Refuse to change unit, stock / no stock, batches or serial numbers while any store has stock or goods are on the way or waiting for a bill; refuse "no stock" off for an active kit. | S | `items.edit_one` |
| 11 | Other costs of making (gas, labour, boxes) and by-products. | Cost = (parts + other costs - value of by-products) / made; by-products may not be worth more than the parts. Show real loss next to the recipe's. | S/M | `recipes.py`, `Recipes.tsx` |
| 12 | Warn when more arrives than was ordered. | Warn, not refuse, above ordered quantity (optional %). | S | `Purchases.tsx`, `Receipts.tsx` |
| 13 | Recall through production. | "Who bought it" also follows batches made from this batch. Needs the production id of #2. | S after #2 | `stock.batch_sales` |

Left out, for large companies: FIFO/LIFO/standard cost, reposting, inspection, putaway, dimensions, packing slips, shipments, work orders and job cards.
