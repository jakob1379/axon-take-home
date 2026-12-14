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

<p class="lead">FastAPI in front of the USGS earthquake API. A three-hour take-home for AXON Networks.</p>

<p class="small">Jakob Stender Guldberg</p>

<!--
This is a small FastAPI gateway in front of the public USGS earthquake API, built in a three-hour time box.
The title is the thesis: the most useful hour went into checking what the live API really does, not only what the brief says.
I will go task, approach, design, the error contract, what probing found, then review, tests and gaps.
-->

---

# Four endpoints and one error shape that never changes

<div class="cols">
<div>

- `GET /v1/events`: earthquakes for five filters, saved
- `GET /v1/events/summary`: total plus the largest event
- `GET /v1/report`: aggregates from the datastore only
- `GET /healthz`: no I/O

</div>
<div>

```json
{
  "error": {
    "code": "upstream_unavailable",
    "message": "safe to show a caller",
    "details": {},
    "request_id": "01HXY..."
  }
}
```

<p class="small">Every non-2xx response has exactly this shape.</p>

</div>
</div>

<!--
The brief asks for a gateway: validate a narrow set of parameters, translate them to USGS names, and store what comes back.
The grading weight is on structure and error handling, not feature count, and the brief says do not gold-plate.
The fixed point is the right-hand side: every failure, ours or upstream, comes out in this one envelope with a request ID.
-->

---

# Spec, tickets, then parallel waves behind a gate

<div class="flow">
  <div class="box"><b>Spec</b><span>PDF transcribed, upstream probed</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>7 tickets</b><span>each with “done when” checks</span></div>
  <div class="arrow">›</div>
  <div class="box hot"><b>Waves</b><span>one subagent per ticket, one owner per file</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Review</b><span>a different model (Gemini)</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Gate</b><span><code>uv run poe all</code> green, diff shown to me</span></div>
</div>

<br>

| Wave | Tickets                | Why together                                      |
| ---- | ---------------------- | ------------------------------------------------- |
| 1    | 01 skeleton            | every later ticket imports it                     |
| 2    | 02 params ‖ 03 client  | they meet only at the upstream param dict         |
| 3    | 04 events + store      | combines 02 and 03                                |
| 4    | 05 summary ‖ 06 report | both read the store, neither writes for the other |
| 5    | 07 docs                | coordinator owns README and NOTES                 |

<!--
I wrote the spec first, then split it into seven tickets with explicit done-when checkboxes.
Tickets ran in waves of parallel subagents; inside a wave no two tickets own the same file, so there are no merge fights.
Each wave went to an independent reviewer on a different model, and nothing moved on until format, lint, deptry, pyrefly and pytest were green and I had seen the diff.
-->

---

# Every side effect comes in through `create_app()`, so tests inject fakes

<div class="cols even" style="grid-template-columns: 4fr 8fr; gap: 40px;">
<div style="display:flex; flex-direction:column; gap:10px;">
  <div class="small" style="margin-bottom:2px;">Seams on <code>app.state</code></div>
  <div class="box seam"><b>http_client</b><span>httpx.AsyncClient, MockTransport in tests</span></div>
  <div class="box seam"><b>clock</b><span>defaults for start and end</span></div>
  <div class="box seam"><b>timer</b><span>duration_ms and the deadline</span></div>
  <div class="box seam"><b>sleep</b><span>retry backoff</span></div>
  <div class="box seam"><b>db_path</b><span>SQLite file, tmp_path in tests</span></div>
</div>
<div style="display:grid; grid-template-columns: 1fr 1fr; gap:12px; align-content:start;">
  <div class="box"><b>middleware.py</b><span>X-Request-ID in, out, and in logs</span></div>
  <div class="box"><b>errors.py</b><span>ApiError and the envelope handlers</span></div>
  <div class="box"><b>params.py</b><span>EventParams → EventQuery</span></div>
  <div class="box hot"><b>usgs.py</b><span>UsgsClient: retries, deadline, error mapping</span></div>
  <div class="box"><b>routes/</b><span>events, summary, report</span></div>
  <div class="box"><b>store.py</b><span>stdlib sqlite3, upsert by id</span></div>
  <div class="box ext"><b>USGS fdsnws/event/1</b><span>/query and /count</span></div>
  <div class="box ext"><b>axon_takehome.sqlite3</b><span>one events table</span></div>
</div>
</div>

<!--
The app factory takes five things: the HTTP client, a wall clock, a monotonic timer, a sleep function, and the database path.
Those five are the only ways the code touches the outside world, so tests swap each one for a fake and stay offline and instant.
The interesting module is usgs.py: all upstream knowledge lives there, and routes never see an httpx response.
-->

---

# A request to `/v1/events` passes five steps, and any failure leaves by one door

<div class="flow">
  <div class="box"><b>Request ID</b><span>accept a safe X-Request-ID or make one</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Validate</b><span>extra="forbid", defaults from clock, window ≤ 90 d</span></div>
  <div class="arrow">›</div>
  <div class="box hot"><b>Fetch</b><span>format=geojson, 3 attempts, 10 s deadline</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Map</b><span>lon, lat, depth; epoch ms → ISO UTC</span></div>
  <div class="arrow">›</div>
  <div class="box"><b>Store, reply</b><span>upsert in a thread, echo the query</span></div>
</div>

<div class="rail">
<b class="accent">Error rail.</b> A validation error or an <code>ApiError</code> from any step goes to one handler in <code>errors.py</code> and becomes the envelope, with the same request ID as the header. Nothing is stored when the upstream call fails.
</div>

<!--
Walk it left to right. Unknown parameters such as offset, format or nodata are rejected before anything reaches USGS.
The client always adds format=geojson, retries 429 and 5xx with 0.5 then 1 second backoff, and gives up at a 10 second deadline.
Every failure is raised as an ApiError and rendered by one handler, so there is exactly one place that builds an error response.
-->

---

<!-- _class: hl-2-3 -->

# Each row of the error table has its own test

| Upstream condition           | Our status      | Our code                  | Test in `test_usgs_client.py`       |
| ---------------------------- | --------------- | ------------------------- | ----------------------------------- |
| 200, valid FeatureCollection | 200             | —                         | `test_200_with_feature_collection…` |
| 204, empty body              | 200, `count: 0` | —                         | `test_no_matches…[204]`             |
| 400, text or JSON body       | 422             | `invalid_query_parameter` | `test_400_maps…[plain-text, json]`  |
| 404                          | 404             | `not_found`               | `test_404_maps_to_not_found`        |
| 429 or 5xx after retries     | 502             | `upstream_unavailable`    | `test_429_or_5xx…[429, 503]`        |
| Timeout or deadline          | 504             | `upstream_timeout`        | `test_timeout_or_deadline…`         |
| Not JSON, or fields missing  | 502             | `upstream_protocol_error` | `test_unreadable_body…` ×3          |

<!--
The spec says a row without a test is not verified, so I used the table as the coverage checklist.
Each row maps to one test, parametrised where the row has several shapes: two 400 bodies, 429 and 503, an httpx timeout and our own deadline.
The endpoint tests repeat the 204 and the 400 rows through the full app, to prove the envelope and request ID come out the other side.
-->

---

<!-- _class: hl-4 -->

# Probing the live API found four places where it differs from the brief

| Situation                      | The brief says  | Live USGS does                       | The client                          |
| ------------------------------ | --------------- | ------------------------------------ | ----------------------------------- |
| No matches                     | 204, empty body | 200, `features: []`                  | treats both as an empty 200         |
| Bad query, `jsonerror`         | 400             | HTTP **200**, `metadata.status: 400` | maps `metadata.status ≥ 400` to 422 |
| `/count` with `limit=20`       | the total       | `20`, not 623                        | sends `/count` filters only         |
| `/count` with `format=geojson` | `text/plain`    | JSON `{"count": N, …}`               | sends `/count` no `format`          |

<p class="small">Probed with curl on 2026-12-14 against API 2.9.0. The table stays the graded contract, so tests cover both.</p>

<!--
This is the slide I care most about. I did not trust the brief's upstream table; I curled the live API first.
The jsonerror case is the dangerous one: a client that only checks the HTTP status reads a rejected query as "no earthquakes".
The count case is silent data corruption: send limit to /count and the total is capped at 20 instead of 623 for January 2024 at M4.5 and up.
-->

---

# Five decisions, each written down with its reason

| Decision                                                               | Why                                                  |
| ---------------------------------------------------------------------- | ---------------------------------------------------- |
| Never forward `nodata`; 204 and empty 200 both become `200 {count: 0}` | a caller must not learn a 204 existed                |
| `/count` gets only `starttime`, `endtime`, `minmagnitude`              | upstream applies `limit` and switches format         |
| Default `start` is `end − 7 d`, not `now − 7 d`                        | otherwise `?end=2024-01-08` alone always fails       |
| SQLite from the stdlib, one table, `INSERT OR REPLACE` by id           | no new dependency; writes run in `asyncio.to_thread` |
| Minimal client: no `Retry-After`, no per-attempt timeout               | scope cut by me to stay in the time box              |

<!--
Every one of these is in NOTES.md with the reasoning, so the reviewer does not have to guess whether a divergence was deliberate.
The start default is the one place I diverge from the spec text; the two rules agree when end is defaulted too.
The last row is a conscious trade: I cut the client to minimal scope, and the gaps it leaves are listed later.
-->

---

<!-- _class: pending -->

<span class="badge">PENDING: /v1/report shape, ticket 06 not approved yet</span>

# The report reads only the datastore, never USGS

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

- SQL aggregates over the stored events
- An empty store is a 200 with zero counts, not an error

<p class="small">Shape taken from <code>routes/report.py</code> as it is now. Ticket 06 is still <code>ready-for-human</code>; replace this slide when it is resolved.</p>

</div>
</div>

<!--
PENDING. The report format is our choice; the current code returns counts per magnitude band, the strongest event and the time range.
Ticket 06 is waiting for my approval of that design, so treat this shape as provisional until the next pass of the deck.
-->

---

# A second model reviewed each wave: five fixes, one rejection

<div class="cols">
<div>
<div class="stats">
  <div class="stat"><b>9</b><span>findings on waves 1–2</span></div>
  <div class="stat"><b class="accent">5</b><span>fixed</span></div>
  <div class="stat"><b>1</b><span>rejected</span></div>
</div>

- Deadline was checked after the backoff sleep: fixed
- `count()` happy path untested: test added
- Weak retry assert: now `sleeps == [0.5, 1.0]`

</div>
<div>

| Outcome               | Findings |
| --------------------- | -------- |
| Fixed                 | 5        |
| Kept, reason in NOTES | 1        |
| Left as is            | 2        |
| Rejected              | 1        |

<p class="small">Review of wave 3 (ticket 04) is queued.</p>

</div>
</div>

<!--
Gemini reviewed every wave independently, with a different model so it does not share the author's blind spots.
The best catch was in the retry loop: the client slept through the backoff even when the deadline had already passed. That is fixed and tested.
Two nits I left on purpose, one I kept with a written reason, and one I rejected, which is the next slide.
-->

---

# I rejected the ContextVar reset, because it would lose the request ID

<div class="cols flip">
<div>

**The finding.** `request_id_var` is set and never reset, which looks like an
async leak.

**Why it does not leak.** Each request runs in its own asyncio task with a
copied context.

**What a reset would break.** uvicorn's access log and the 500 handler both run
after the middleware returns. They would log `request_id: "-"`.

</div>
<div>

```python
async def request_id_middleware(request, call_next):
    incoming = request.headers.get("X-Request-ID", "")
    request_id = (
        incoming if _SAFE_REQUEST_ID.fullmatch(incoming)
        else uuid4().hex
    )
    request_id_var.set(request_id)
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response
```

</div>
</div>

<!--
The reviewer flagged the un-reset ContextVar as a classic leak. That is right in threaded code but not here.
Starlette runs each request in its own task, and tasks copy the context, so one request cannot see another's ID.
Resetting it in finally would drop the ID from exactly the places it matters most, the access log and the 500 response, so I kept it and wrote the reasoning into NOTES.
-->

---

# 67 tests run offline in under five seconds, with 97 % line coverage

<div class="cols flip">
<div>

- Network: `httpx.MockTransport`, never our own code
- Time: fake clock, timer and sleep; no real sleeps
- Store: a fresh SQLite file per test in `tmp_path`
- Coverage misses: `__main__`, `server.py`, two lines in `usgs.py`

</div>
<div>

```python
class FakeClock:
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

<!--
The spec asked for focused, offline, deterministic tests that mock the transport, not our own code. That is what MockTransport gives.
The fake clock is the trick: sleeping just moves time forward, so a retry test can assert the exact backoff schedule and a deadline test can jump sixty seconds instantly.
The uncovered lines are the uvicorn entrypoint and the TransportError branch in the client; the report shows them as they are.
-->

---

# The gaps are known and written down

- Ignores `Retry-After`; backs off on its own schedule
- No per-attempt timeout: one hung request can take httpx's 5 s default
- 3xx and 401 become `upstream_unavailable`, not `upstream_protocol_error`
- No tests yet for 429-then-200, an XML 400 body, or a malformed feature
- The connection-error branch (`usgs.py` 112–113) has no test

<!--
These are the honest weak spots, all from my NOTES and the ticket 03 comment, not discovered by the reviewer.
The per-attempt timeout is the one I would fix first: today the deadline is checked between attempts, so a single slow attempt is bounded only by httpx's default.
None of these hide a wrong answer from the caller; they make the failure slower or labelled less precisely.
-->

---

# The code is AI-assisted; the scope, gates and decisions are mine

<div class="cols">
<div>

| Part                          | How                                          |
| ----------------------------- | -------------------------------------------- |
| Scaffold and tooling          | my own copier template                       |
| Spec, tickets, upstream probe | Claude Code; spec and tickets reviewed by me |
| Tickets 01–04                 | Claude Code subagents                        |
| Code review                   | Gemini, a different model                    |

</div>
<div>

- Single-owner files per ticket
- `uv run poe all` green before each wave
- I see every changed line in a `difft` diff
- Scope cuts are mine, and logged

</div>
</div>

<p class="small">Logged as it happened in NOTES.md, one row per part.</p>

<!--
Almost all of the code is AI-assisted, and I say so plainly; NOTES.md has one row per part, written as the work happened.
What I did by hand is the control: the spec and tickets, the file ownership, the gate, reading every diff, and the scope decisions such as cutting the client to minimal.
I can explain every line, and I am happy to be quizzed on any of them.
-->

---

# Next: bound each attempt, then close the test gaps

1. Per-attempt timeout set to the time left before the deadline
2. Honour `Retry-After` on 429
3. Map unexpected statuses to `upstream_protocol_error`
4. Tests for 429-then-200, an XML 400 body and a malformed feature
5. <span class="accent">PENDING:</span> finish waves 4–5 (summary, report, docs)
   and the wave 3 review

<!--
The order is by risk: the timeout bound first, because it is the only gap that can make a caller wait longer than the deadline promises.
Then the retry and mapping refinements, then the missing tests.
The last line is the work still in flight at the time of this deck; the next pass will update it.
-->

---

# Try it: four curl calls show the contract

```bash
uv sync && uv run axon-takehome          # http://127.0.0.1:8000

curl -s 'localhost:8000/v1/events?start=2024-01-01&end=2024-02-01&min_magnitude=7'
curl -s 'localhost:8000/v1/events/summary?start=2024-01-01&end=2024-02-01'
curl -s 'localhost:8000/v1/report'
curl -si 'localhost:8000/v1/events?offset=2' -H 'X-Request-ID: demo-1'
```

<p class="small">The last call is a 422 envelope with <code>request_id: "demo-1"</code> echoed in the body and the header.</p>

<!--
If there is time, run these live. The first call should include the Noto Peninsula M7.5 from January 2024.
The last one is the contract in miniature: an upstream-only parameter is rejected before reaching USGS, and the request ID I sent comes back in both places.
-->
