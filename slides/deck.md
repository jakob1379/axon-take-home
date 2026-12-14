---
marp: true
theme: seismo
size: 16:9
paginate: true
html: true
footer: USGS gateway, AXON Networks take-home
---

<!-- _class: title -->
<!-- _paginate: false -->
<!-- _footer: "" -->

<svg class="trace" viewBox="0 -60 1280 260" preserveAspectRatio="none" aria-hidden="true">
  <polyline fill="none" stroke="#5a6573" stroke-width="1.6" stroke-linejoin="round" points="0,60 6,60 12,59 18,59 24,61 30,61 36,62 42,60 48,60 54,59 60,59 66,59 72,61 78,62 84,61 90,60 96,59 102,59 108,59 114,61 120,61 126,62 132,59 138,58 144,59 150,59 156,61 162,62 168,61 174,60 180,59 186,58 192,59 198,60 204,62 210,61 216,61 222,59 228,58 234,60 240,61 246,62 252,61 258,60 264,59 270,58 276,58 282,61 288,62 294,61 300,60 306,59 312,59 318,60 324,60 330,61 336,62 342,61 348,60 354,58 360,59 366,61 372,61 378,61 384,60 390,59 396,59 402,59 408,60 414,61 420,61 426,62 432,60 438,59 444,59 450,59 456,62 462,61 468,61 474,60 480,59 486,59 492,60 498,61 504,61 510,62 516,61 522,59 528,59 534,60 540,61 546,62 552,62 558,61 564,59 570,59 576,60 582,60 588,61 594,62 600,59 606,59 612,58 618,59 624,61 630,61 636,63 642,61 648,58 654,57 660,58 666,59 672,64 678,63 684,64 690,57 696,54 702,56 708,61 714,64 720,64 726,60 732,58 738,56 744,57 750,60 756,62 762,62 768,60 774,59 780,58 786,58"/>
  <polyline fill="none" stroke="#2346d8" stroke-width="2.2" stroke-linejoin="round" points="786,58 792,36 798,157 804,153 810,149 816,38 822,-11 828,-47 834,28 840,127 846,184 852,153 858,84 864,-23 870,-2 876,61 882,104 888,119 894,114 900,42 906,38 912,18 918,53 924,73 930,80 936,72 942,62 948,46 954,48 960,52 966,69 972,71 978,68 984,66 990,52 996,51 1002,57 1008,63 1014,64 1020,66 1026,62 1032,56 1038,55 1044,58 1050,60 1056,65 1062,63 1068,61 1074,58 1080,57 1086,58 1092,61 1098,62 1104,62 1110,61 1116,59 1122,58 1128,59 1134,59 1140,62 1146,62 1152,61 1158,59 1164,58 1170,58 1176,60 1182,61 1188,62 1194,60 1200,59 1206,59 1212,59 1218,59 1224,61 1230,62 1236,61 1242,59 1248,59 1254,58 1260,60 1266,61 1272,62 1278,61"/>
</svg>

# A small gateway that checks USGS instead of trusting it

<p class="lead">This FastAPI service sits in front of the USGS earthquake API. It is a three-hour take-home for AXON Networks.</p>

<p class="small">Jakob Stender Guldberg</p>

<!--
This FastAPI gateway sits in front of the public USGS earthquake API, and I built it in a three-hour time box.
The title states my thesis. I spent the most useful hour checking what live USGS returns, not only what the brief says.
I will cover the task, my approach, the design, the error contract, and what the USGS probe found. Then I will show the review, the tests, and the open gaps.
-->

---

<!-- _class: code-tight -->

# Four endpoints share one error shape that never changes

<div class="cols">
<div>

- `GET /v1/events` takes five query parameters, forwards three as USGS filters,
  and saves the events
- `GET /v1/events/summary` returns the total count and the largest event
- `GET /v1/report` computes aggregates from the datastore alone
- `GET /healthz` responds with no I/O

</div>
<div>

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

<p class="small">Every 4xx and 5xx response has exactly this shape.</p>

</div>
</div>

<!--
The brief asks for a small gateway. The service must check a narrow set of parameters, map those parameters to USGS names, and store the results.
Grading weighs structure and error handling over feature count, and the brief warns against extra features.
The envelope on the right is the fixed contract. Every failure, whether from our gateway or from USGS, uses this shape and includes a request ID.
-->

---

# Eight scoped tasks ran in gated stages from one spec

<div class="flow">
  <div class="box"><b>Spec</b><span>transcribe the PDF and probe USGS</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>8 tasks</b><span>each has “done when” checks</span></div>
  <div class="arrow">›</div>
  <div class="box hot"><b>Stages</b><span>dependency order, one owner per file</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Review</b><span>independent review on every stage</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Gate</b><span><code>uv run poe all</code> passes and I read the diff</span></div>
</div>

| Stage | Tasks                  | Why this order                                                  |
| ----- | ---------------------- | --------------------------------------------------------------- |
| 1     | 01 skeleton            | every later task imports this base                              |
| 2     | 02 params ‖ 03 client  | the two tasks meet only at the USGS parameter dict              |
| 3     | 04 events + store      | this task combines tasks 02 and 03                              |
| 4     | 05 summary ‖ 06 report | each owns its route; summary writes `store.py`, report reads it |
| 5     | 07 docs                | README and NOTES updated after code                             |
| 6     | 08 README redesign     | last, once the code and docs were final                         |

<p class="small">After stage 4, a code-health scan and quality review proposed fixes; I accepted or rejected each one.</p>

<!--
I wrote the spec first and probed live USGS. Then I split the spec into eight scoped tasks with clear done-when checks. The eighth task, a README rewrite, ran last.
The tasks ran in dependency stages. Inside each stage, no two tasks touch the same file, so edits stayed isolated.
After each stage, an independent review checked the diff. The next stage waited until format, lint, deptry, pyrefly, and pytest passed and I read the diff.
I kept the code minimal. Small structural fixes went into the code; issues that needed more code went into NOTES instead. After stage 4, I ran a code-health scan and a quality review. Both only proposed fixes, and I accepted or rejected each one.
-->

---

# `create_app()` injects the side effects tests must control

<div class="cols even" style="grid-template-columns: 4fr 8fr; gap: 40px;">
<div style="display:flex; flex-direction:column; gap:8px;">
  <div class="small" style="margin-bottom:2px;">Seams on <code>app.state</code></div>
  <div class="box seam"><b>http_client</b><span>httpx.AsyncClient (MockTransport in tests)</span></div>
  <div class="box seam"><b>clock</b><span>sets default start and end</span></div>
  <div class="box seam"><b>timer</b><span>measures duration_ms and deadline</span></div>
  <div class="box seam"><b>sleep</b><span>controls retry backoff</span></div>
  <div class="box seam"><b>db_path</b><span>SQLite file (tmp_path in tests)</span></div>
</div>
<div style="display:grid; grid-template-columns: 1fr 1fr; gap:12px; align-content:start;">
  <div class="box"><b>middleware.py</b><span>reads and echoes X-Request-ID, logs each request</span></div>
  <div class="box"><b>errors.py</b><span>defines ApiError and the envelope handlers</span></div>
  <div class="box"><b>params.py</b><span>maps EventParams to EventQuery</span></div>
  <div class="box hot"><b>usgs.py</b><span>UsgsClient handles retries, deadline, and errors</span></div>
  <div class="box"><b>routes/</b><span>events, summary, and report endpoints</span></div>
  <div class="box"><b>store.py</b><span>upserts by id and runs the report SQL</span></div>
  <div class="box ext"><b>USGS fdsnws/event/1</b><span>/query and /count endpoints</span></div>
  <div class="box ext"><b>axon_takehome.sqlite3</b><span>stores one events table</span></div>
</div>
</div>

<!--
The app factory accepts five dependencies: the HTTP client, a wall clock, a monotonic timer, a sleep function, and the database path.
Those five seams are every side effect a test needs to control; the USGS base URL is a constant and logs go to stdout. Tests replace each seam with a fake, so the test suite stays offline and instant.
The key module is usgs.py. All USGS knowledge lives in usgs.py, so the routes never see an httpx response.
-->

---

# Each `/v1/events` request runs five steps, and every error uses one handler

<div class="flow">
  <div class="box"><b>Request ID</b><span>accept a safe X-Request-ID or create one</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Check params</b><span>extra="forbid", clock defaults, window ≤ 90 d</span></div>
  <div class="arrow">›</div>
  <div class="box hot"><b>Fetch</b><span>format=geojson, 3 attempts, no retry after 10 s</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Map</b><span>read lon, lat, depth and convert epoch ms to ISO UTC</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Store and reply</b><span>upsert off the event loop and echo the query</span></div>
</div>

<div class="rail">
<b class="accent">Error rail.</b> Any validation error or <code>ApiError</code> goes to a handler in <code>errors.py</code>. Every handler renders through <code>error_response</code>, which returns the error envelope with the same request ID as the response header. When the USGS call fails, the gateway stores nothing.
</div>

<!--
Follow the request from left to right. The gateway rejects unknown parameters such as offset, format, or nodata before any call reaches USGS. Years outside 2 to 9998 are also a 422, because Python's datetime fails at the edges of its range.
The USGS client adds format=geojson to every /query call, never to /count, and retries 429, 5xx, or a failed connection after 0.5 seconds and then 1 second. No retry starts after 10 seconds.
Upstream failures raise an ApiError and bad parameters raise a validation error; both render through error_response in errors.py. This design keeps all error formatting in one place.
-->

---

<!-- _class: hl-2-3 -->

# Each row of the error table has its own test

| USGS response                      | Our status      | Our code                  | Test (module or contract)                                        |
| ---------------------------------- | --------------- | ------------------------- | ---------------------------------------------------------------- |
| 200 with a valid FeatureCollection | 200             | —                         | `test_events_happy_path…`                                        |
| 204 with an empty body             | 200, `count: 0` | —                         | `test_events_204_mapped…`                                        |
| 400 with a text or JSON body       | 422             | `invalid_query_parameter` | `test_client_error_maps…` ×2, `test_events_upstream_400…` ×3     |
| 404                                | 404             | `not_found`               | `test_client_error_maps…[404]`                                   |
| 429, 5xx or no connection, retried | 502             | `upstream_unavailable`    | `test_429_5xx_or_unreachable…` ×3                                |
| Timeout or exceeded deadline       | 504             | `upstream_timeout`        | `test_timeout_or_deadline…` ×2                                   |
| Body that does not decode or parse | 502             | `upstream_protocol_error` | `test_unreadable_body…` ×3, `test_events_upstream_malformed…` ×2 |

<!--
The spec treats any row without a test as unchecked, so I used this error table as my coverage checklist.
Each row has at least one test. Some rows are pinned by both the module and the blind contract tests, so the table cites both layers. Multi-case rows use parametrised inputs. Those inputs cover three 400 bodies, 429, 503 and a refused connection, an httpx timeout, our deadline, and five unreadable bodies: not JSON, no features, bad gzip, a time out of range, and a non-numeric count. Bad upstream data is always a 502, never a 500.
The endpoint tests also run the 204 and 400 cases through the full app. Those tests prove the response shape, error envelope, and request ID reach the caller.
-->

---

<!-- _class: hl-4 -->

# Live USGS differs from the brief in four ways

| Situation                      | The brief says  | Live USGS returns                    | The USGS client                  |
| ------------------------------ | --------------- | ------------------------------------ | -------------------------------- |
| No matches                     | 204, empty body | 200 with `features: []`              | returns an empty 200 for both    |
| Bad query with `jsonerror`     | 400             | HTTP **200**, `metadata.status: 400` | maps `metadata.status` like HTTP |
| `/count` with `limit=20`       | the total       | `20`, not 623                        | sends only filters to `/count`   |
| `/count` with `format=geojson` | `text/plain`    | JSON `{"count": N, …}`               | omits `format` on `/count`       |

<p class="small">I probed USGS API 2.9.0 with curl on 2026-12-14. Because the brief's table stays the graded contract, our tests cover both behaviours.</p>

<!--
This slide matters most to me. I did not trust the brief's USGS table, so I probed live USGS with curl first.
The jsonerror case creates a real hazard. A client that checks only the HTTP status reads a rejected query as zero earthquakes.
The /count case corrupts data silently. For January 2024 at M4.5 or higher, sending limit=20 caps the total at 20 instead of 623.
-->

---

# Five of the fourteen design decisions in NOTES.md, with their reasons

| Decision                                                             | Why                                                       |
| -------------------------------------------------------------------- | --------------------------------------------------------- |
| Never forward `nodata`, and map 204 or empty 200 to `200 {count: 0}` | a caller must not learn a 204 existed                     |
| Send only `starttime`, `endtime`, and `minmagnitude` to `/count`     | USGS applies `limit` and switches the response format     |
| Default `start` to `end − 7 d` instead of `now − 7 d`                | otherwise `?end=2024-01-08` alone always fails            |
| Use stdlib SQLite with one table and `INSERT OR REPLACE` by `id`     | adds no dependency, and writes run in `asyncio.to_thread` |
| Keep `X-Request-ID` only when it matches `[A-Za-z0-9._-]{1,128}`     | blocks log injection and uses a uuid4 for bad values      |

<!--
I recorded each of these five decisions in NOTES.md with its reason, so a reviewer knows every choice was deliberate.
The start default is the only place I depart from the spec text. Both rules give the same result when the caller omits end.
The request-ID check is our one security decision. Because a caller's ID enters our logs, the middleware replaces any unsafe value with a uuid4.
NOTES.md records nine more decisions: two pydantic models because defaults need the injected clock, duration_ms measuring USGS calls only, the ContextVar we never reset, one log line per request, the local observability stack, two test layers, bad upstream data as a 502 and never a 500, years outside 2 to 9998 as a 422, and the report SQL in store.py. I cover the ContextVar shortly.
-->

---

<!-- _class: code-tight -->

# The report reads from the datastore and never calls USGS

<div class="cols">
<div>

```json
{
  "total_events": 0,
  "by_magnitude": {
    "below_4": 0,
    "from_4_to_5": 0,
    "from_5_to_6": 0,
    "from_6_to_7": 0,
    "at_least_7": 0,
    "unknown": 0
  },
  "strongest": null,
  "earliest": null,
  "latest": null
}
```

</div>
<div>

- SQL queries compute every aggregate over stored events
- Magnitude bands use half-open ranges, so `from_4_to_5` means 4 ≤ m < 5
- `unknown` counts events that carry no magnitude
- An empty datastore returns 200 with zeros and nulls, not an error

<p class="small">Response shape and SQL from <code>store.py</code>.</p>

</div>
</div>

<!--
The spec leaves the report format to us and only requires analysis of stored data. Because of that rule, /v1/report never calls USGS.
read_report in store.py runs three SELECT statements: total count with earliest and latest times, counts per magnitude band, and the strongest event. The route only calls read_report through asyncio.to_thread.
AI chose the band names and half-open edges, and I approved those choices.
The known gap is that the three SELECT statements do not share one snapshot. A write between those queries can make the totals and the bands disagree, so I logged the gap in NOTES.md without changing the queries.
-->

---

# Independent review of every stage raised 13 findings

<div class="cols">
<div>
<div class="stats">
  <div class="stat"><b>13</b><span>findings on tasks 01–06</span></div>
  <div class="stat"><b class="accent">7</b><span>fixed</span></div>
  <div class="stat"><b>1</b><span>rejected</span></div>
</div>

- I fixed a retry bug that checked the deadline after backoff sleep
- The summary now runs `/count` and `/query` together, so it waits for the
  slower call, not for both in turn
- NOTES.md records that the report's three SELECTs do not share one snapshot

</div>
<div>

| Outcome                 | Findings |
| ----------------------- | -------- |
| Fixed                   | 7        |
| Logged in NOTES.md      | 2        |
| Kept as is, with reason | 3        |
| Rejected                | 1        |

<p class="small">Every finding has a recorded resolution.</p>

</div>
</div>

<!--
Each stage went through an independent review by a different model family (see AI usage in NOTES.md) to avoid sharing the implementation's assumptions.
The strongest finding hit the retry loop. The USGS client slept through backoff even after the deadline passed, so I fixed that bug and added a test.
On the summary route, the review caught that /count and /query ran in sequence, doubling latency and the effective deadline. I accepted that finding, and the summary now runs both calls with asyncio.gather.
I left three small nits with reasons, logged two issues in NOTES.md instead of changing code, and rejected one finding. The next slide explains that rejection.
-->

---

<!-- _class: code-wide -->

# I rejected the ContextVar reset because a reset loses the request ID

<div class="cols flip">
<div class="prose-sm">

<p><strong>The finding.</strong> The middleware sets <code>request_id_var</code> and never resets the variable, which looks like an async leak.</p>
<p><strong>Why it does not leak.</strong> Each request runs in its own asyncio task with a copied context.</p>
<p><strong>What a reset breaks.</strong> The 500 handler and the logged traceback of an unhandled exception run outside the middleware. A reset would give both the default <code>"-"</code>.</p>

</div>
<div>

```python
async def request_id_middleware(request, call_next):
    incoming = request.headers.get("X-Request-ID", "")
    request_id = (
        incoming if _SAFE_REQUEST_ID.fullmatch(incoming) else uuid4().hex
    )
    request_id_var.set(request_id)
    ...  # call_next, then log the access line in finally
    response.headers["X-Request-ID"] = request_id
    return response
```

</div>
</div>

<!--
The reviewer flagged the un-reset ContextVar as a classic async leak. That warning applies to threaded code, not to asyncio code.
Starlette runs each request in its own asyncio task with a copied context, so one request cannot see another request's ID.
A reset in a finally block would drop the request ID from the 500 response and the logged traceback, which both run outside the middleware. Those two places need the ID most, so I kept the code and logged my reasoning in NOTES.md.
-->

---

<!-- _class: code-tight -->

# 91 offline tests pass in seconds with 98 % coverage and an 80 % floor

<div class="cols even">
<div>

- Two layers: 44 module and 47 blind contract tests
- Network calls hit `httpx.MockTransport`, never mocks of our own code
- A fake clock, timer, and sleep remove all real sleeps
- Each test uses a fresh SQLite file under `tmp_path`
- Uncovered lines are the uvicorn entrypoint and `utc_now`

</div>
<div>

```python
class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def timer(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
```

</div>
</div>

<p class="small">Also run as a user in three scripted sessions: no bad input gave a 5xx, and an outage gave a 502 in about 1.5 s.</p>

<!--
The spec requires focused, offline, deterministic tests that mock the HTTP transport instead of our own code. MockTransport meets that rule, so no test ever calls live USGS.
The fake clock advances virtual time during each sleep call. Retry tests assert the exact backoff schedule, and the deadline test jumps 9.5 seconds instantly.
Coverage below 80 percent fails the test run. Only the uvicorn entrypoint and the default wall clock stay uncovered, and the report shows those lines as they are.
Beyond the suite, I ran the service and used it from the outside, with only the README and the API docs: a first-time user following the README, an integrator sending about 80 requests to break the error contract, and an operator testing restarts, an upstream outage, and concurrent requests. Data survived restarts without double counting. Their findings are on the structural-issues slide.
-->

---

# Blind tests from another model family passed on the first run and caught 3 of 3 planted bugs

<div class="flow">
  <div class="box"><b>Spec and interface</b><span>how to build the app and which URLs to fake</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Blind test author</b><span>sees only the spec and interface, no code</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Contract tests</b><span><code>tests/contract/</code></span></div>
  <div class="arrow">⇄</div>
  <div class="box"><b>Implementation</b><span>code under <code>src/</code></span></div>
  <div class="arrow">›</div>
  <div class="box hot"><b>I sort each failure</b><span>compare the failure against the spec</span></div>
</div>

<div class="branches">
  <div class="box"><b>Test misread the spec</b><span>send the failure and spec quote back, still with no code</span></div>
  <div class="box"><b>Code is wrong</b><span>fix the code and leave the test untouched</span></div>
</div>

<div class="stats">
  <div class="stat"><b>18</b><span>tests (33 cases) passed on the first run</span></div>
  <div class="stat"><b>92 %</b><span>coverage from these tests alone on that run</span></div>
  <div class="stat"><b class="accent">3 / 3</b><span>planted contract bugs caught</span></div>
</div>

<!--
When one model writes both code and tests, both can share the same error or the tests can adapt to the code.
To prevent that risk, the contract tests were written blind from the spec and an interface sheet by a different model family (see AI usage in NOTES.md), without access to the implementation.
All 18 contract tests passed on the first run against the implementation, and those tests alone reached 92 percent coverage.
To check test strength, I planted three contract bugs in a copy of the code. I sent limit to /count, mapped 404 to 502, and left 204 unhandled. The blind tests caught all three bugs.
When a contract test fails, I sort the failure against the spec. If the test misread the spec, I send the failure and spec quote back without showing the code. If the code is wrong, the code is fixed and the test stays untouched.
-->

---

# Seventeen known structural issues live in NOTES.md, not in extra code

- The summary endpoint makes separate `/count` and `/query` calls that can
  disagree
- `/v1/events` does not say when `limit` cut the results: 20 returned where the
  summary said 24
- The report counts what is stored, so a summary total of 623 sits next to a
  report total of 1
- The report's three SELECTs share no snapshot, and each store call opens a new
  connection with no indexes
- A database failure is a generic 500 `internal_error`, and the fetched data is
  lost

<p class="small">NOTES.md lists all seventeen under "Known structural issues". Client fixes are under "What I would do with more time".</p>

<!--
These gaps are the main trade-offs. I kept the code minimal and logged each gap instead. Testing the running service as a user found the limit, report-total, and database-failure gaps.
The summary gap surprises people most. If an event arrives between the two USGS calls, the response can report total zero with a non-null largest event.
The report total follows the brief, because the summary stores only the largest event, but it surprised users.
The other eleven issues are smaller. They cover fixed-width UTC text for MIN and MAX of time, an OpenAPI schema that shows FastAPI's default 422 body, repeated parameters where the last value wins, duration_ms scope, and a shared coverage file during concurrent pytest runs. They also include the summary echoing limit and order_by, gather letting the other call finish after one fails, an observability stack checked offline only, an unescaped message in the error log line, a cancelled request logged as status 500, and a Starlette deprecation warning.
-->

---

# The code is AI-assisted, while I owned the scope, gates, and decisions

<div class="cols">
<div>

| Part                   | How                                  |
| ---------------------- | ------------------------------------ |
| Scaffold and tooling   | my own copier template               |
| Spec, tasks, probe     | AI-assisted, reviewed by me          |
| Code, docs, slides     | AI-assisted, one owner per file      |
| Logging, observability | AI-assisted, after the core task     |
| Code review            | per stage, different model family    |
| Blind tests            | contract and logging, other family   |
| User testing           | 3 sessions using README and API docs |
| Code-health cleanup    | AI scan and fixes, cross-reviewed    |
| Test-suite slimming    | AI proposal, cross-family debate     |

</div>
<div>

- A model that never saw the code wrote the contract tests
- `uv run poe all` had to pass before each stage started
- I read every changed line in a `difft` diff
- I make and log every scope cut

</div>
</div>

<p class="small">Tools: Claude Code (Claude Opus 5.5) for implementation; Gemini 4 Neon for review and the blind contract and logging tests; Claude Haiku 5.5 agents for user testing; desloppify for the code-health scan. NOTES.md logs each part and how it was checked.</p>

<!--
Almost all of the code is AI-assisted, and I state that plainly. NOTES.md has one row per part, recorded as the work happened.
I controlled the work by hand. I reviewed the spec and tasks, set file ownership, enforced the quality gate, and read every diff. I also sorted contract-test failures and made scope cuts, such as keeping the USGS client minimal.
I can explain every line in this codebase, and you can ask me about any line.
-->

---

# Next steps bound each attempt and honour `Retry-After`

1. Set each attempt timeout to the time left before the deadline
2. Honour `Retry-After` and map 3xx and 401 responses to
   `upstream_protocol_error`
3. Add tests for 429-then-200 recovery, an XML 400 body, and a feature with
   missing fields

<!--
This list follows risk order. The per-attempt timeout comes first: an attempt that starts just before the deadline can run httpx's 5-second default timeout past it, to about 15 seconds.
Next come the retry and error-mapping improvements, followed by the missing tests.
The structural issues on the earlier slide stay logged in NOTES.md until a change needs them fixed.
-->

---

# Four curl calls show the full gateway contract

```bash
uv run axon-takehome          # http://127.0.0.1:8000

curl -s 'localhost:8000/v1/events?start=2024-01-01&end=2024-02-01&min_magnitude=7'
curl -s 'localhost:8000/v1/events/summary?start=2024-01-01&end=2024-02-01'
curl -s 'localhost:8000/v1/report'
curl -si 'localhost:8000/v1/events?offset=2' -H 'X-Request-ID: demo-1'
```

<p class="small">The last call returns a 422 envelope and echoes <code>request_id: "demo-1"</code> in both the body and the header.</p>

<!--
If time allows, run these four commands live. The first call should include the Noto Peninsula M7.5 earthquake from January 2024.
The fourth call shows the contract in one request. The gateway rejects a USGS-only parameter before any call reaches USGS. The response also echoes the request ID I sent in both the body and the header.
-->

---

<!-- _class: code-tight -->

# Bonus: every request logs one line, and a local stack graphs it

```text
WARNING axon_takehome.errors [demo-1] code=upstream_unavailable status=502 message="USGS could not be reached."
INFO axon_takehome.access [demo-1] method=GET path=/v1/events status=502 duration_ms=1516.9
```

- One logfmt line per request, including unhandled 500s; stdlib `logging` only
- Every 5xx `ApiError` also logs its code, so a 502 has a visible cause
- `observability/`: Alloy ships stdout to Loki; Grafana shows rate by status,
  p50/p95/p99 latency by path, upstream errors by code, and warnings and errors

```bash
docker compose -f observability/docker-compose.yml up --build
# dashboard: http://localhost:3000/d/gateway
```

<!--
Only if time allows. The two log lines are real output from a run with USGS unreachable, with the timestamps cut. This was added after the core task, in response to user testing: an upstream outage gave a clean 502, but the log did not say why.
The app change is small: the request-ID middleware also writes the access line, and the ApiError handler logs 5xx errors. Blind tests written from the same interface sheet by a different model family pass 14 of 14.
The stack is a local demo, not deployment config: Grafana runs with anonymous admin and Alloy mounts the Docker socket. Logs go to stdout, so in production the platform ships them.
-->
