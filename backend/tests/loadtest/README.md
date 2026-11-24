# Load test (Locust)

Small-launch capacity check: **20 concurrent users**, **one uvicorn worker**,
**SQLite** — mirroring the Render Starter deployment (see `render.yaml`).

## Files

- `locustfile.py` — the scenario (register, login, dashboard, filtered mentions,
  opening a thread, pasting a mention, the playground, and a budgeted 500-row CSV
  upload). A `409 ingest_busy` on an overlapping CSV import is the *expected* answer
  and counts as a success.
- `run_loadtest.py` — starts one throwaway single-worker server on a temporary
  SQLite file, runs Locust headless, samples peak RSS, prints the report, and
  deletes the test data afterwards. **Use this; do not run `locust` directly.**

## Requirements

The load test is a local/dev tool and is intentionally **not** part of the
production image. It needs two extra packages (see `backend/requirements-dev.txt`):

```
pip install locust psutil
```

It also imports `requests` (already pulled in by the app dependencies). Any Python
that has the app dependencies **and** `locust`/`psutil` works — the runner starts
the server with the same interpreter that runs it (`sys.executable`), so keep both
sets in one environment.

## Run

```
cd backend
py -3.12 tests/loadtest/run_loadtest.py
py -3.12 tests/loadtest/run_loadtest.py --users 20 --spawn-rate 5 --time 90s
```

## Pass criteria (from the launch spec)

- normal pages **p95 < 1000 ms**
- **zero errors**
- peak RSS **< 400 MB**
- at least 200 requests (otherwise the percentiles are not trustworthy)

Heavy one-off operations (register, login, the 500-row CSV import) are reported
separately because they are not "normal pages".

> Note: `POST /mentions/upload-csv` runs in the threadpool (a plain `def` endpoint)
> precisely so a large import cannot stall the single event loop that serves every
> other request — that is what keeps the normal-page p95 well under the 1 s bar
> while CSV imports are in flight.
