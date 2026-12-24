# RetailersWish screens

```sh
npm install
npm run dev        # with the server running on port 8000
npm run build      # the server then serves dist/
npm test           # tax sums, discounts, payments, barcodes
npm run test:day   # a full shop day in a real browser, against a real server
npm run test:more  # the other features, the same way
npm run test:payroll  # attendance, advances and salaries, the same way
npm run test:panel # sign-up, paying, the admin areas and the service's panel
```

The browser tests need PostgreSQL, uv, `pdftoppm` and [Playwright](https://playwright.dev)
with Chromium. They save pictures of the screens and prints in `tests/out`.

- `src/device.ts` keeps bills on the counter until the server has them. A bill and
  its number are stored in one step, so a power cut cannot lose or repeat a number.
- `src/taxes.ts` must give the same answers as `backend/app/taxes.py`.
- `src/panel` is the service's own panel, built as a second page, `panel.html`. It shares the
  building blocks in `src/ui.tsx`, and its files are never kept on a counter.
- `src/App.tsx` lists the tabs and the permission each one needs. Hiding a tab is
  only a convenience, because the server checks every request.
- A barcode scanner acts as a very fast keyboard that ends with Enter. `Finder` and
  `useTyping` in `src/ui.tsx` handle scans, also when the cursor is in another box.
