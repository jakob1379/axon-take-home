---
marp: true
theme: default
size: 16:9
paginate: true
---

<!-- _class: lead -->
<!-- _paginate: false -->

# A small gateway that checks USGS instead of trusting it

A FastAPI service in front of the USGS earthquake API. A three-hour take-home
for AXON Networks.

Jakob Stender Guldberg

<!--
This FastAPI gateway sits in front of the public USGS earthquake API, and I built it in a three-hour time box.
The title states my thesis. I spent the most useful hour checking what live USGS returns, not only what the brief says.
I will cover the task, my approach, the design, the error contract, and what the USGS probe found. Then I will show the review, the tests, and the open gaps.
-->

---

# Four endpoints

- `GET /v1/events` takes five query parameters, forwards three as USGS filters,
  and saves the events
- `GET /v1/events/summary` returns the total count and the largest event
- `GET /v1/report` computes aggregates from the datastore alone
- `GET /healthz` responds with no I/O

<!--
The brief asks for a small gateway. The service must check a narrow set of parameters, map those parameters to USGS names, and store the results.
Grading weighs structure and error handling over feature count, and the brief warns against extra features.
-->

---

# Every 4xx and 5xx response has one shape

```json
{
  "error": {
    "code": "upstream_unavailable",
    "message": "safe to show a caller",
    "details": {},
    "request_id": "4297152f66ce46a6…"
  }
}
```

<!--
This envelope is the fixed contract. Every failure, whether from our gateway or from USGS, uses this shape and includes a request ID.
-->

---

# Eight scoped tasks ran in gated stages from one spec

| Stage | Tasks                  | Why this order                         |
| ----- | ---------------------- | -------------------------------------- |
| 1     | 01 skeleton            | every later task imports it            |
| 2     | 02 params ‖ 03 client  | they meet only at the USGS params      |
| 3     | 04 events + store      | combines 02 and 03                     |
| 4     | 05 summary ‖ 06 report | summary writes the store, report reads |
| 5     | 07 docs                | after the code                         |
| 6     | 08 README redesign     | last                                   |

<!--
I wrote the spec first and probed live USGS. Then I split the spec into eight scoped tasks with clear done-when checks. The eighth task, a README rewrite, ran last.
The tasks ran in dependency stages. Inside each stage, no two tasks touch the same file, so edits stayed isolated.
After each stage, an independent review checked the diff. The next stage waited until format, lint, deptry, pyrefly, and pytest passed and I read the diff.
I kept the code minimal. Small structural fixes went into the code; issues that needed more code went into NOTES instead. After stage 4, I ran a code-health scan and a quality review. Both only proposed fixes, and I accepted or rejected each one.
-->

---

# `create_app()` injects every side effect a test controls

| Seam          | Used for                | In tests        |
| ------------- | ----------------------- | --------------- |
| `http_client` | calls to USGS           | `MockTransport` |
| `clock`       | default start and end   | fake clock      |
| `timer`       | `duration_ms`, deadline | fake timer      |
| `sleep`       | retry backoff           | fake sleep      |
| `db_path`     | SQLite file             | `tmp_path`      |

All USGS knowledge lives in `usgs.py`. Routes never see an httpx response.

<!--
The app factory accepts five dependencies: the HTTP client, a wall clock, a monotonic timer, a sleep function, and the database path.
Those five seams are every side effect a test needs to control; the USGS base URL is a constant and logs go to stdout. Tests replace each seam with a fake, so the test suite stays offline and instant.
The key module is usgs.py. All USGS knowledge lives in usgs.py, so the routes never see an httpx response.
-->

---

# Each `/v1/events` request runs five steps

1. **Request ID**: accept a safe `X-Request-ID` or create one
2. **Check params**: `extra="forbid"`, clock defaults, window ≤ 90 days
3. **Fetch**: `format=geojson`, 3 attempts, no retry after 10 s
4. **Map**: lon, lat, depth; epoch ms to ISO UTC
5. **Store and reply**: upsert off the event loop

Every error renders through `error_response`. A failed USGS call stores nothing.

<!--
Follow the request from step one to five. The gateway rejects unknown parameters such as offset, format, or nodata before any call reaches USGS. Years outside 2 to 9998 are also a 422, because Python's datetime fails at the edges of its range.
The USGS client adds format=geojson to every /query call, never to /count, and retries 429, 5xx, or a failed connection after 0.5 seconds and then 1 second. No retry starts after 10 seconds.
Upstream failures raise an ApiError and bad parameters raise a validation error; both render through error_response in errors.py. This design keeps all error formatting in one place.
-->

---

# Each row of the error table has its own test

| USGS response            | Gateway response              |
| ------------------------ | ----------------------------- |
| 200 with features        | 200                           |
| 204, empty body          | 200, `count: 0`               |
| 400                      | 422 `invalid_query_parameter` |
| 404                      | 404 `not_found`               |
| 429, 5xx, no connection  | 502 `upstream_unavailable`    |
| timeout or deadline      | 504 `upstream_timeout`        |
| body that does not parse | 502 `upstream_protocol_error` |

<!--
The spec treats any row without a test as unchecked, so I used this error table as my coverage checklist.
Each row has at least one test. Some rows are pinned by both the module and the blind contract tests. Multi-case rows use parametrised inputs. Those inputs cover three 400 bodies, 429, 503 and a refused connection, an httpx timeout, our deadline, and five unreadable bodies: not JSON, no features, bad gzip, a time out of range, and a non-numeric count. Bad upstream data is always a 502, never a 500.
The endpoint tests also run the 204 and 400 cases through the full app. Those tests prove the response shape, error envelope, and request ID reach the caller.
-->

---

# Live USGS differs from the brief in four ways

| Case                       | Brief        | Live USGS                   |
| -------------------------- | ------------ | --------------------------- |
| no matches                 | 204          | 200, `features: []`         |
| bad query, `jsonerror`     | 400          | 200, `metadata.status: 400` |
| `/count` with `limit=20`   | the total    | `20`, not 623               |
| `/count`, `format=geojson` | `text/plain` | JSON                        |

Probed USGS API 2.9.0 with curl on 2026-12-14. Tests cover both behaviours.

<!--
This slide matters most to me. I did not trust the brief's USGS table, so I probed live USGS with curl first.
The client returns an empty 200 for both no-match forms, maps metadata.status like an HTTP status, sends only filters to /count, and omits format there.
The jsonerror case creates a real hazard. A client that checks only the HTTP status reads a rejected query as zero earthquakes.
The /count case corrupts data silently. For January 2024 at M4.5 or higher, sending limit=20 caps the total at 20 instead of 623.
Because the brief's table stays the graded contract, our tests cover both behaviours.
-->

---

# Five of fourteen design decisions in NOTES.md

- Never forward `nodata`; map 204 and empty 200 to `200 {count: 0}`
- Send only `starttime`, `endtime`, `minmagnitude` to `/count`
- Default `start` to `end − 7 d`, so `?end=2024-01-08` alone works
- Stdlib SQLite, one table, `INSERT OR REPLACE` by `id`
- Keep `X-Request-ID` only if it matches `[A-Za-z0-9._-]{1,128}`

<!--
I recorded each of these five decisions in NOTES.md with its reason, so a reviewer knows every choice was deliberate.
Nodata: a caller must not learn a 204 existed. Count: USGS applies limit and switches the response format. SQLite: no new dependency, and writes run in asyncio.to_thread.
The start default is the only place I depart from the spec text. Both rules give the same result when the caller omits end.
The request-ID check is our one security decision. Because a caller's ID enters our logs, the middleware replaces any unsafe value with a uuid4.
NOTES.md records nine more decisions: two pydantic models because defaults need the injected clock, duration_ms measuring USGS calls only, the ContextVar we never reset, one log line per request, the local observability stack, two test layers, bad upstream data as a 502 and never a 500, years outside 2 to 9998 as a 422, and the report SQL in store.py. I cover the ContextVar shortly.
-->

---

# The report reads from the datastore and never calls USGS

- SQL computes every aggregate over stored events
- Half-open magnitude bands: `from_4_to_5` means 4 ≤ m < 5
- `unknown` counts events with no magnitude
- An empty datastore returns 200 with zeros and nulls

<!--
The spec leaves the report format to us and only requires analysis of stored data. Because of that rule, /v1/report never calls USGS.
read_report in store.py runs three SELECT statements: total count with earliest and latest times, counts per magnitude band, and the strongest event. The route only calls read_report through asyncio.to_thread.
AI chose the band names and half-open edges, and I approved those choices.
The known gap is that the three SELECT statements do not share one snapshot. A write between those queries can make the totals and the bands disagree, so I logged the gap in NOTES.md without changing the queries.
-->

---

# Independent review of every stage raised 13 findings

| Fixed | Logged in NOTES.md | Kept, with reason | Rejected |
| ----- | ------------------ | ----------------- | -------- |
| 7     | 2                  | 3                 | 1        |

- Fixed: retries slept through backoff after the deadline passed
- Fixed: the summary runs `/count` and `/query` together
- Logged: the report's three SELECTs share no snapshot

<!--
Each stage went through an independent review by a different model family (see AI usage in NOTES.md) to avoid sharing the implementation's assumptions. The 13 findings cover tasks 01 to 06.
The strongest finding hit the retry loop. The USGS client slept through backoff even after the deadline passed, so I fixed that bug and added a test.
On the summary route, the review caught that /count and /query ran in sequence, doubling latency and the effective deadline. I accepted that finding, and the summary now runs both calls with asyncio.gather.
I left three small nits with reasons, logged two issues in NOTES.md instead of changing code, and rejected one finding. The next slide explains that rejection.
-->

---

# I rejected the ContextVar reset

- **Finding:** the middleware sets `request_id_var` and never resets it
- **No leak:** each request runs in its own asyncio task with a copied context
- **A reset breaks things:** the 500 handler and the logged traceback run
  outside the middleware, so both would get `"-"`

<!--
The reviewer flagged the un-reset ContextVar as a classic async leak. That warning applies to threaded code, not to asyncio code.
Starlette runs each request in its own asyncio task with a copied context, so one request cannot see another request's ID.
A reset in a finally block would drop the request ID from the 500 response and the logged traceback, which both run outside the middleware. Those two places need the ID most, so I kept the code and logged my reasoning in NOTES.md.
-->

---

# 91 offline tests, 98 % coverage, 80 % floor

- 44 module tests and 47 blind contract tests
- Network calls hit `httpx.MockTransport`, never mocks of our code
- A fake clock, timer, and sleep remove all real sleeps
- Each test gets a fresh SQLite file under `tmp_path`

Three scripted user sessions: no bad input gave a 5xx, and an outage gave a 502
in about 1.5 s.

<!--
The spec requires focused, offline, deterministic tests that mock the HTTP transport instead of our own code. MockTransport meets that rule, so no test ever calls live USGS.
The fake clock advances virtual time during each sleep call. Retry tests assert the exact backoff schedule, and the deadline test jumps 9.5 seconds instantly.
Coverage below 80 percent fails the test run. Only the uvicorn entrypoint and the default wall clock stay uncovered, and the report shows those lines as they are.
Beyond the suite, I ran the service and used it from the outside, with only the README and the API docs: a first-time user following the README, an integrator sending about 80 requests to break the error contract, and an operator testing restarts, an upstream outage, and concurrent requests. Data survived restarts without double counting. Their findings are on the structural-issues slide.
-->

---

# Blind contract tests caught 3 of 3 planted bugs

- Written by another model family from the spec and interface only
- 18 tests (33 cases) passed on the first run, 92 % coverage alone
- Planted: `limit` sent to `/count`, 404 mapped to 502, 204 unhandled
- On failure: a misread test goes back with the spec quote; wrong code gets
  fixed and the test stays

<!--
When one model writes both code and tests, both can share the same error or the tests can adapt to the code.
To prevent that risk, the contract tests were written blind from the spec and an interface sheet by a different model family (see AI usage in NOTES.md), without access to the implementation.
All 18 contract tests passed on the first run against the implementation, and those tests alone reached 92 percent coverage.
To check test strength, I planted three contract bugs in a copy of the code. I sent limit to /count, mapped 404 to 502, and left 204 unhandled. The blind tests caught all three bugs.
When a contract test fails, I sort the failure against the spec. If the test misread the spec, I send the failure and spec quote back without showing the code. If the code is wrong, the code is fixed and the test stays untouched.
-->

---

# Seventeen known issues live in NOTES.md, not in code

- `/count` and `/query` in the summary can disagree
- `/v1/events` does not say when `limit` cut the results
- The report counts what is stored, not what USGS has
- The report's SELECTs share no snapshot; no indexes
- A database failure is a generic 500 and the data is lost

<!--
These gaps are the main trade-offs. I kept the code minimal and logged each gap instead. Testing the running service as a user found the limit, report-total, and database-failure gaps.
The summary gap surprises people most. If an event arrives between the two USGS calls, the response can report total zero with a non-null largest event.
The limit gap: 20 returned where the summary said 24. The report total follows the brief, because the summary stores only the largest event, but a summary total of 623 next to a report total of 1 surprised users.
Each store call also opens a new connection. Client fixes are under "What I would do with more time".
The other eleven issues are smaller. They cover fixed-width UTC text for MIN and MAX of time, an OpenAPI schema that shows FastAPI's default 422 body, repeated parameters where the last value wins, duration_ms scope, and a shared coverage file during concurrent pytest runs. They also include the summary echoing limit and order_by, gather letting the other call finish after one fails, an observability stack checked offline only, an unescaped message in the error log line, a cancelled request logged as status 500, and a Starlette deprecation warning.
-->

---

# The code is AI-assisted; I owned scope, gates, and decisions

- `uv run poe all` had to pass before each stage
- I read every changed line in a `difft` diff
- A model that never saw the code wrote the contract tests
- I made and logged every scope cut

NOTES.md logs each part, the tool used, and how it was checked.

<!--
Almost all of the code is AI-assisted, and I state that plainly. NOTES.md has one row per part, recorded as the work happened.
The scaffold and tooling come from my own copier template. Claude Code with Claude Opus 5.5 did the implementation; Gemini 4 Neon did review and the blind contract and logging tests; Claude Haiku 5.5 agents did user testing; desloppify did the code-health scan.
I controlled the work by hand. I reviewed the spec and tasks, set file ownership, enforced the quality gate, and read every diff. I also sorted contract-test failures and made scope cuts, such as keeping the USGS client minimal.
I can explain every line in this codebase, and you can ask me about any line.
-->

---

# Next steps

1. Bound each attempt's timeout by the time left before the deadline
2. Honour `Retry-After`; map 3xx and 401 to `upstream_protocol_error`
3. Test 429-then-200, an XML 400 body, and a feature with missing fields

<!--
This list follows risk order. The per-attempt timeout comes first: an attempt that starts just before the deadline can run httpx's 5-second default timeout past it, to about 15 seconds.
Next come the retry and error-mapping improvements, followed by the missing tests.
The structural issues on the earlier slide stay logged in NOTES.md until a change needs them fixed.
-->

---

# Demo

```bash
uv run axon-takehome
curl -s 'localhost:8000/v1/events?start=2024-01-01&end=2024-02-01&min_magnitude=7'
curl -s 'localhost:8000/v1/events/summary?start=2024-01-01&end=2024-02-01'
curl -s 'localhost:8000/v1/report'
curl -si 'localhost:8000/v1/events?offset=2' -H 'X-Request-ID: demo-1'
```

The last call returns a 422 envelope with `request_id: "demo-1"` in body and
header.

<!--
If time allows, run these four commands live. The first call should include the Noto Peninsula M7.5 earthquake from January 2024.
The fourth call shows the contract in one request. The gateway rejects a USGS-only parameter before any call reaches USGS. The response also echoes the request ID I sent in both the body and the header.
-->

---

# Bonus: one log line per request, and a local Grafana stack

- One logfmt line per request, including unhandled 500s; stdlib `logging` only
- Every 5xx `ApiError` also logs its code, so a 502 has a visible cause
- `observability/`: Alloy ships stdout to Loki; Grafana graphs rate, latency,
  and upstream errors

```bash
docker compose -f observability/docker-compose.yml up --build
```

<!--
Only if time allows. This was added after the core task, in response to user testing: an upstream outage gave a clean 502, but the log did not say why.
The dashboard is at localhost:3000/d/gateway. It shows rate by status, p50/p95/p99 latency by path, upstream errors by code, and warnings and errors.
The app change is small: the request-ID middleware also writes the access line, and the ApiError handler logs 5xx errors. Blind tests written from the same interface sheet by a different model family pass 14 of 14.
The stack is a local demo, not deployment config: Grafana runs with anonymous admin and Alloy mounts the Docker socket. Logs go to stdout, so in production the platform ships them.
-->
