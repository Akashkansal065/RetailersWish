# RetailersWish screens

```sh
npm install
npm run dev        # with the server running on port 8000
npm run build      # the server then serves dist/
npm test           # tax sums, discounts, payments, barcodes
npm run test:day   # a full shop day in a real browser, against a real server
npm run test:more  # the other features, the same way
npm run test:books        # average cost, locked months, imports and matching with the GST portal
npm run test:payroll      # attendance, advances and salaries, the same way
npm run test:panel        # sign-up, paying, the admin areas and the service's panel
npm run test:sign-in      # codes by SMS, Google, a forgotten password, one phone in two shops
npm run test:privacy      # notices, consent, requests, breaches
npm run test:goods-in     # freight, kits, shifts, coupons, held goods, requests between stores
npm run test:compared     # let-go dues, slabs, stopped batches, holidays, money in and out
npm run test:gstins       # several GSTINs, starting clean, shared costs, entries that repeat, the fingerprint device
npm run test:linked       # two shops together, orders from an account link, supplier files, the code at sign-in, GSTR-9
npm run test:devices      # receipt printer, cash drawer, scale, the customer's screen, the other languages
npm run test:study        # leave, free items, contracts, counts by batch, cheques, tax taken off, credit given back
npm run test:daily        # the menu, moving in from Tally, the product list, cashiers, alerts, the assistant's entries
npm run test:medical      # a medical store
npm run test:distributor  # a distributor, with a phone on the beat
```

The browser tests need PostgreSQL, uv, `pdftoppm` and [Playwright](https://playwright.dev)
with Chromium. They save pictures of the screens and prints in `tests/out`.

- `src/device.ts` keeps bills on the counter until the server has them. A bill and
  its number are stored in one step, so a power cut cannot lose or repeat a number.
- `src/taxes.ts` and `src/offers.ts` must give the same answers as `backend/app/taxes.py`
  and `offers.py`.
- `src/panel` is the service's own panel, built as a second page, `panel.html`. It shares the
  building blocks in `src/ui.tsx`, and its files are never kept on a counter.
- Orders taken on a beat wait in the same way, in the outbox of `src/device.ts`.
- Medicines are counted in strips. `packs` and `ofTablets` in `src/format.ts` turn parts of
  a strip into tablets.
- `src/language.ts` swaps words on the page for those in `src/hi.ts`, `gu.ts`, `mr.ts` and `ta.ts`. A new text goes into all four.
  For another language add such a file, and name it in `language.ts`. Texts in table cells are also listed in `cells.ts`.
- `src/devices.ts` talks to a receipt printer (USB or serial) and a scale (serial) in Chrome and Edge. `src/escpos.ts` turns the
  same receipt that the print window prints into the printer's commands. Both have only met stand-ins so far.
- `src/menu.tsx` finds pages by their name and by the `words` of a tab in `src/App.tsx`.
- `src/alerts.ts` and `src/sw.js` show alerts from the server. An iPhone allows them only for an app on the home screen.
- The look follows `DESIGN.md` in the root. Paper has its own rules, at the end of `src/style.css`.
- `src/App.tsx` lists the tabs and the permission each one needs. Hiding a tab is
  only a convenience, because the server checks every request. Tabs marked
  `only` appear when the shop says it is a medical store or a distributor.
- A barcode scanner acts as a very fast keyboard that ends with Enter. `Finder` and
  `useTyping` in `src/ui.tsx` handle scans, also when the cursor is in another box.
