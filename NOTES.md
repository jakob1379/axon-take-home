# Notes

## Approach

1. **The spec first.** I turned the brief into a working spec, then probed the
   live API once. Probing found behaviours the brief does not mention (see
   "Upstream behaviour found by probing" below). The client handles them, and
   the tests still follow the brief's error table.
2. **Small, isolated units of work.** The spec was split into eight scoped tasks
   with explicit acceptance checks and non-overlapping file ownership, built in
   dependency order: app skeleton, then parameters and USGS client, then
   `/v1/events` and SQLite store, then `/v1/events/summary` and `/v1/report`,
   then documentation.
3. **A quality gate between stages.** Ruff format and lint, deptry, pyrefly, and
   pytest (with an 80% coverage floor) had to pass on the combined checkout
   before the next stage started.
4. **Independent review.** Each stage was reviewed independently (see AI usage).
   Every finding was accepted or rejected with a recorded reason; the rejected
   one is under Decisions.
5. **Minimal scope.** I built the smallest code that meets the contract, and
   wrote structural issues down below instead of coding around them.

Design in one line: `create_app()` injects every side effect the tests must
control (HTTP client, clock, monotonic timer, sleep, db path), so the tests run
offline and deterministic with `httpx.MockTransport` and fakes, never by mocking
our own code.

## Decisions and trade-offs

- **`nodata` is never forwarded.** An upstream 204 and an upstream 200 with
  `features: []` both become 200 `{"count": 0, "events": []}`, and the client
  reports `upstream_status` 200 for both, so callers never learn a 204 existed.
- **`/count` receives only `starttime`, `endtime` and `minmagnitude`.** Probing
  showed that USGS `/count` applies `limit` (with `limit=20` it returns `20`)
  and switches to JSON when `format=geojson` is sent.
- **The default `start` is `end − 7 days`**, not `now − 7 days` as the spec
  says. The two are the same when `end` is defaulted too. The literal rule would
  make `?end=2024-01-08` on its own always fail validation.
- **Request parameters are typed with pydantic models** (`EventParams` raw,
  `EventQuery` resolved). The defaults need the injected clock, which a query
  model cannot reach, so there are two models.
- **SQLite through the stdlib `sqlite3` module**, one `events` table upserted by
  `id` (`INSERT OR REPLACE`). Writes run in `asyncio.to_thread`, so they do not
  block the event loop. Nothing is stored when the upstream call fails.
- **`meta.duration_ms` measures the upstream call(s) only**, not the SQLite
  write, using an injected monotonic timer.
- **The request ID lives in a `ContextVar` that is never reset.** An outside
  review suggested resetting it in `finally`; I rejected that. Each request is
  its own asyncio task with a copied context, so nothing leaks, and a reset
  would drop the ID from the 500 handler and from the logged traceback of an
  unhandled exception, which both run outside the middleware.
- **Logs are one logfmt line per request on stdout.** The middleware writes
  `method= path= status= duration_ms=` with the request ID, for every response
  including unhandled 500s, so uvicorn's own access log is turned off. Every 5xx
  `ApiError` also logs `code= status= message=` at WARNING, so an operator can
  see why a 502 happened. The logged path is percent-encoded, so a crafted URL
  cannot forge a log line or a `status=` field. Stdlib `logging` only; shipping
  the logs is the platform's job.
- **`observability/` is a local demo stack, not deployment config.** Alloy tails
  the gateway container's stdout into Loki, and a provisioned Grafana dashboard
  shows request rate by status, p50/p95/p99 latency by path, upstream errors by
  code, and warning and error lines. Image tags are pinned. Grafana runs with
  anonymous admin and Alloy mounts the Docker socket, both acceptable on a
  laptop only.
- **Request IDs** are accepted only if they match `[A-Za-z0-9._-]{1,128}`, to
  prevent log injection. Anything else is replaced with a uuid4.
- **Two test layers.** Module tests (`tests/test_*.py`) cover each component.
  Contract tests (`tests/contract/`) were written blind from the spec and an
  interface sheet, by a different model family (see AI usage), so a
  misunderstanding shared by the code and its own tests shows up as a contract
  failure. Upstream is always `httpx.MockTransport`; the live API is never
  called in tests. The suite has 91 tests (44 module, 47 contract) at 98%
  coverage; coverage below 80% fails the run.
- **Bad upstream data is a 502, never a 500.** A body that does not decode or
  parse (bad gzip, malformed JSON, a time out of range) maps to
  `upstream_protocol_error`. Redirects are not followed, so `TooManyRedirects`
  cannot occur and is not handled.
- **Years outside 2..9998 are rejected with 422.** Python's `datetime` fails at
  the edges of its range; a tighter floor such as 1900 would reject real
  historical USGS events.
- **The report SQL and its response models live in `store.py`**, so
  `routes/report.py` is only the router.

## Upstream behaviour found by probing

Checked once against the live API (version 2.9.0) before writing the client:

- **No matches** comes back as 200 with `"features": []`, not the 204 the brief
  describes. Both give the same empty result.
- **A bad request with `jsonerror=true`** comes back as HTTP **200** with
  `metadata.status: 400` and the reason in `metadata.error`. A client that
  checks only the HTTP status reads that as "no matches", so the client maps a
  FeatureCollection whose `metadata.status` is 400 or more to that status.
- **The success content type** is `application/json`, not
  `application/geo+json`, so the client parses the body and ignores the header.
- **A plain-text 400** starts with `Error 400: Bad Request` and then the reason
  (e.g. `Bad limit value "20001"`). The reason goes into `error.details`.
- **`/count` applies `limit` and switches to JSON with `format=geojson`**; see
  Decisions.

## Known structural issues

Found while building and reviewing. Documented rather than fixed, to keep the
code minimal.

- **The summary makes two upstream requests that can disagree.** `/count` and
  `/query` are separate calls, so an event arriving between them can give
  `total: 0` with a non-null `largest`.
- **Every store call opens a new SQLite connection** and runs
  `CREATE TABLE IF NOT EXISTS`. A connection opened once in the lifespan would
  be the upgrade. There are no indexes on `time` or `magnitude`.
- **`MIN`/`MAX(time)` are correct only because times are stored as fixed-width
  UTC text** (`…000Z`). Change the format and the ordering breaks silently.
- **The report's three SELECTs are not one snapshot**, so a write between them
  can make the totals and the bands disagree. An explicit read transaction would
  fix it.
- **A database failure is a generic 500 `internal_error`.** It is in the
  envelope, but it has no specific code, and only the logging contract test
  checks the 500 (not that the fetched data is lost). User testing with a
  read-only working directory confirmed it: `/v1/events` fetched from USGS,
  failed to store, and returned 500, so the fetched data was lost.
- **`/v1/events` does not say when results are cut off by `limit`.** `count` is
  the number returned. A user asked for 2024-Q1 events with magnitude 6 or more
  and got 20, where the summary said 24.
- **The report counts what is stored, not what was summarised.** The summary
  stores only the largest event, so a summary total of 623 sits next to a report
  total of 1. This follows the brief but surprised users.
- **The OpenAPI schema documents FastAPI's default 422 body**, not our error
  envelope, and the parameters have no descriptions (date format, 90-day
  window).
- **A repeated known parameter is accepted** (`min_magnitude=1&min_magnitude=2`
  uses the last value), while unknown parameters are rejected. `/v1/report`
  accepts unknown parameters. A trailing slash gives a 307 redirect, not an
  error.
- **`meta.duration_ms`** spans the upstream call on `/v1/events` and the
  concurrent `/count` + `/query` on `/v1/events/summary`, retries and backoff
  included. `meta.upstream_requests` is a constant 2 and does not count retries.
- **Running pytest concurrently in one checkout corrupts the coverage report**
  (shared `.coverage` file). Set `COVERAGE_FILE` per run in CI.
- **The summary echoes `limit` and `order_by`** in `query` even though it does
  not use them: it always asks for the single largest event.
- **The summary runs `/count` and `/query` with `asyncio.gather`**, so it takes
  as long as the slower call, within one deadline. If one call fails, `gather`
  raises at once but lets the other finish in the background (`TaskGroup` would
  cancel it). That call is bounded by its own deadline, so `gather` is the
  simpler choice.
- **The observability stack was checked offline only**: `docker compose config`,
  JSON and YAML parsing, and the LogQL regexes against sample log lines. Alloy's
  config, Loki's default config and the dashboard queries have not run against
  live containers in this environment.
- **A request cancelled mid-flight would be logged as `status=500`**, because
  the access line is written in a `finally` that only sees a status once a
  response exists. Untested: it depends on whether the server cancels the
  request when the client disconnects.
- **The error log's `message="..."` is not escaped.** All current messages are
  fixed strings without quotes, so the logfmt stays valid today.
- **Starlette warns that `TestClient` on `httpx` is deprecated** in favour of
  `httpx2`.

## Tested as a user

Besides the test suite, the service was run and used from the outside in three
scripted sessions that used only the README and the API docs: a first-time user
following the README, an integrator trying to break the error contract (about 80
requests: bad dates, NaN, huge limits, odd request IDs, wrong methods), and an
operator testing persistence, restarts, an upstream outage and concurrent
requests. No bad input produced a 5xx. An upstream outage gave a 502 envelope in
about 1.5 s. Data survived restarts without double counting. The findings are
under Known structural issues.

## What I would do with more time

- USGS client: honour `Retry-After`; use a per-attempt timeout that is the time
  left before the deadline (today one hung request can take up to httpx's 5 s
  default); map unexpected statuses (3xx, 401) to `upstream_protocol_error`
  instead of `upstream_unavailable`.
- Tests for 429-then-200 recovery, an XML 400 body and a feature with missing or
  mistyped fields.

## AI usage

AI work ran in [T3 Code](https://github.com/pingdotgg/t3code) driving Claude
Code (Claude Opus 5.5), with Gemini 4 Neon (medium) used for independent code
reviews and blind contract tests. "Claude Code" in the table below means that
setup. Every change was checked against `uv run poe all` (Ruff format and lint,
deptry, pyrefly, pytest with an 80% coverage floor) and reviewed before
proceeding.

| Part                                                                                                                                                                                                                                                  | AI-assisted or manual                                                                                     | Tool                                                             | Notes                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Project scaffold (`flake.nix`, `pyproject.toml`, CI, tooling)                                                                                                                                                                                         | Generated from my own copier template [postmodern-python](https://github.com/jakob1379/postmodern-python) | copier                                                           | Set up before the task arrived                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| Local AI tool configuration                                                                                                                                                                                                                           | AI-assisted                                                                                               | Claude Code                                                      | Set up before the task arrived; not included in the submission                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| Working spec and task breakdown                                                                                                                                                                                                                       | AI-assisted                                                                                               | Claude Code                                                      | Transcribed from the task PDF, split into 8 scoped tasks; not included in the submission (the brief is confidential)                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Working conventions (task scoping and file ownership)                                                                                                                                                                                                 | AI-assisted                                                                                               | Claude Code                                                      | Stage ordering and non-overlapping file ownership rules; not included in the submission                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| Upstream probe (live USGS API)                                                                                                                                                                                                                        | AI-assisted                                                                                               | Claude Code                                                      | `curl` against live USGS; found `/count` honours `limit` and `jsonerror` 400 arrives as HTTP 200                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| App skeleton (`app.py`, `errors.py`, `middleware.py`, `server.py`, `tests/test_app.py`)                                                                                                                                                               | AI-assisted                                                                                               | Claude Code                                                      | Built from the spec and task scope                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Query parameters (`params.py`, `tests/test_params.py`)                                                                                                                                                                                                | AI-assisted                                                                                               | Claude Code                                                      | `EventQuery` switched to a pydantic `BaseModel` during integration                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Code reviews                                                                                                                                                                                                                                          | AI-assisted                                                                                               | Gemini 4 Neon (medium) via T3 Code                               | Independent review by a different model family; raw review notes are not included in the submission, outcomes are summarised in this file                                                                                                                                                                                                                                                                                                                                                                                                                            |
| USGS client (`usgs.py`, `tests/test_usgs_client.py`)                                                                                                                                                                                                  | AI-assisted                                                                                               | Claude Code                                                      | Cut to minimal scope on my instruction                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `/v1/events` + SQLite store (`routes/events.py`, `store.py`, `tests/test_routes.py`)                                                                                                                                                                  | AI-assisted                                                                                               | Claude Code                                                      | Duplicate `EventQuery.echo()` removed during integration                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `/v1/events/summary` (`routes/summary.py`, `tests/test_routes.py`)                                                                                                                                                                                    | AI-assisted                                                                                               | Claude Code                                                      | Duplicated time serializer merged into `usgs.UtcMillis` during integration                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `/v1/report` (`routes/report.py`, `tests/test_routes.py`)                                                                                                                                                                                             | AI-assisted                                                                                               | Claude Code                                                      | Band names and half-open band edges were AI choices                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| README rewrite                                                                                                                                                                                                                                        | AI-assisted                                                                                               | Claude Code                                                      | Run, endpoints, layout, tests                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| Slide deck (`slides/`)                                                                                                                                                                                                                                | AI-assisted                                                                                               | Claude Code (Claude Opus 5.5)                                    | Built in passes from `NOTES.md`, review outcomes, and test output                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| Blind contract tests (`tests/contract/test_contract.py`)                                                                                                                                                                                              | AI-assisted, cross-family                                                                                 | Gemini 4 Neon (medium) via T3 Code                               | Written from the spec and an interface sheet only, in a checkout without the implementation. 18 tests (33 cases) passed on the first run against the Claude-written code and cover 92% on their own (91.6% on the final code). Mutation check: 3 contract bugs planted in a copy of the code (`/count` receiving `limit`; upstream 404 mapped to 502; upstream 204 on `/query` unhandled) were each caught. Only edit after landing: `ruff format` and one line split.                                                                                               |
| Packaging, config, and review fixes: `Dockerfile` (PYTHONPATH/HOST, install from `uv.lock`), `.dockerignore`, `.gitignore`, `pyproject.toml` (coverage minimum, deptry cleanup), `__main__` guard, review fixes in `params.py`/`usgs.py`/`summary.py` | AI-assisted                                                                                               | Claude Code                                                      | Tracked against review resolutions                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Code-health cleanup (`src/`, `tests/`)                                                                                                                                                                                                                | AI-assisted                                                                                               | Claude Code (desloppify scan), Gemini 4 Neon review              | Applied in cycles: report models moved into `store.py`; bad upstream data, `DecodingError` and connect errors mapped to 502; year bounds; plain-text 400 reason trimmed; duplicate test routes removed. Each change passed `uv run poe all`; Gemini reviewed the final batch. Scan output not included in the submission                                                                                                                                                                                                                                             |
| Quality review proposals                                                                                                                                                                                                                              | AI-assisted                                                                                               | Claude Code                                                      | Proposals only; each was accepted or rejected individually; not included in the submission                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| User testing of the running service                                                                                                                                                                                                                   | AI-assisted                                                                                               | Claude Haiku 5.5 agents                                          | Three scripted sessions against a frozen copy of the code, README and API docs only; see Tested as a user                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| Request and error logging (`middleware.py`, `errors.py`, `server.py`, `tests/test_app.py`)                                                                                                                                                            | AI-assisted                                                                                               | Claude Code                                                      | Built against a written interface sheet; 3 module tests at landing, later folded into the slimmed suite                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| Blind logging tests (`tests/contract/test_logging.py`)                                                                                                                                                                                                | AI-assisted, cross-family                                                                                 | Gemini 4 Neon (medium) via T3 Code                               | Written from the same interface sheet in a checkout without the feature: 12 of 14 failed there, all on missing log records; 14 of 14 pass against the implementation. Not edited after landing                                                                                                                                                                                                                                                                                                                                                                       |
| Observability stack (`observability/`, README section)                                                                                                                                                                                                | AI-assisted                                                                                               | Claude Code                                                      | Image tags looked up on Docker Hub; validated offline only (see Known structural issues)                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| Test suite slimming (`tests/test_*.py`)                                                                                                                                                                                                               | AI-assisted                                                                                               | Claude Code (Claude Opus 5.5) with Gemini 4 Neon (medium) review | Module tests cut where the blind contract tests already pin the behaviour; the three endpoint test files merged into `tests/test_routes.py`; storage checked through `/v1/report` instead of raw SQL. 124 → 91 tests (77 → 44 module), 1014 → 544 module test lines, coverage unchanged at 97.65%. Of 49 seeded single-line bugs the old suite caught 37 and the new one catches 44; the 5 survivors are minor edges (request-ID length cap, upstream message truncation, summary `duration_ms` units, tie order of `strongest`, non-400 error status in a 200 body) |
| Dependency bumps and security scan (`.github/workflows/`, `pyproject.toml`, `Dockerfile`)                                                                                                                                                             | AI-assisted                                                                                               | Claude Code (Claude Opus 5.6)                                    | All eight Dependabot bumps landed together; TruffleHog's Lob detector excluded, because it reported three pytest function names as live keys. The build, artifact and SBOM steps of `release.yml` were run in a throwaway workflow; the PyPI publish was not                                                                                                                                                                                                                                                                                                         |
| Release SBOM (`.github/workflows/release.yml`)                                                                                                                                                                                                        | AI-assisted                                                                                               | Claude Code (Claude Opus 5.6)                                    | The SBOM listed no packages, because Syft does not look inside a wheel or sdist. It now scans the built wheel installed with its locked runtime dependencies. Checked against `uv.lock` in a throwaway workflow; attaching to a real release was not                                                                                                                                                                                                                                                                                                                 |
| Template leftovers (`CONTRIBUTING.md`, `README.md`)                                                                                                                                                                                                   | AI-assisted                                                                                               | Claude Code (Claude Opus 5.6)                                    | `CONTRIBUTING.md` described the project template, not this repository, and the README already covers setup, checks and CI, so it was deleted. The README no longer says to commit a `flake.lock` that is already committed                                                                                                                                                                                                                                                                                                                                           |

**Written by hand (Jakob Stender Guldberg):** the project template,
[postmodern-python](https://github.com/jakob1379/postmodern-python), built
before the task. During the task I directed and checked the work rather than
typing the code: I reviewed the spec and task breakdown, set file ownership,
enforced the quality gate, read every diff, sorted contract-test failures
against the spec, and made the scope cuts, such as keeping the USGS client
minimal.
