# Offline billing trial

A rough billing screen that answers one question: can two counters keep billing
without internet, then reconnect, with no bill lost or numbered twice?

This is throwaway code. It has no logins, no GST and no printing. Run it on your
own computer only, and do not enter real shop data.

## Run it

You need Python 3.11 or newer and PostgreSQL.

```sh
createdb offline_trial
pip install -r requirements.txt
DATABASE_URL=postgresql:///offline_trial uvicorn server:app
```

Open http://localhost:8000 and name the counter. For a second counter, open the
same address in another browser or a private window. To see it work offline, stop
the server, make some bills, then start the server again.

## How it works

- Each device that takes a counter gets its own number series, such as
  `S1/2627/000001`. GST allows several series, so counters never need to agree
  on the next number.
- The device takes the next number and stores the bill in one step.
- A bill stays "waiting" until the server confirms it. The server recognises a
  repeated bill by its ID, so sending it twice changes nothing.
- Two offline counters can sell the same last piece. Both bills are kept and the
  stock shows below zero.

## Known limits

- Bills that have not been sent exist only on that device. If its browser data is
  cleared or its disk fails before it reconnects, they are lost.
- Bill dates come from the device clock, so a wrong clock gives a wrong date.
- Offline pages need HTTPS once the server is not on `localhost`.

## Test it

This needs Node 22 or newer, Playwright, and an empty database.

```sh
createdb offline_trial_test
DATABASE_URL=postgresql:///offline_trial_test node tests/two_counters.mjs
```
