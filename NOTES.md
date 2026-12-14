# Notes

## Approach

1. **The spec first.** I turned the PDF into `.scratch/usgs-gateway/spec.md`,
   then probed the live API once. Probing found four behaviours the brief does
   not mention (see spec §1, "Observed upstream behavior"). The client handles
   them, and the tests still follow the brief's error table.
2. **Seven tickets, run in waves.** Each ticket has "done when" checkboxes. The
   waves were 01 → 02 ‖ 03 → 04 → 05 ‖ 06 → 07. Every file has one owner, so
   parallel agents never edit the same file (`docs/agents/parallel-work.md`).
3. **A gate between waves.** Format, lint, deptry, pyrefly and pytest on the
   combined checkout before the next wave starts.
4. **An independent review by a different model** (Gemini) after each wave. Each
   finding was accepted or rejected with a reason
   (`.scratch/usgs-gateway/reviews/`).
5. **Minimal scope.** I built the smallest code that meets the contract, and
   wrote structural issues down below instead of coding around them.

Design in one line: `create_app()` injects every side effect (HTTP client,
clock, monotonic timer, sleep, db path), so the tests run offline and
deterministic with `httpx.MockTransport` and fakes, never by mocking our own
code.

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
  would drop the ID from uvicorn's access log (written after the app returns)
  and from the 500 handler (which runs outside the middleware).
- **Request IDs** are accepted only if they match `[A-Za-z0-9._-]{1,128}`, to
  prevent log injection. Anything else is replaced with a uuid4.

## Known structural issues

Found while building and reviewing. Documented rather than fixed, to keep the
code minimal.

- **The summary makes two upstream requests that can disagree.** `/count` and
  `/query` are separate calls, so an event arriving between them can give
  `total: 0` with a non-null `largest`.
- **Store reads and writes live in different places.** Writes are in `store.py`;
  the report's SQL is in `routes/report.py`. A second reader should move the
  reads into `store.py`.
- **Every store call opens a new SQLite connection** and runs
  `CREATE TABLE IF NOT EXISTS`. A connection opened once in the lifespan would
  be the upgrade. There are no indexes on `time` or `magnitude`.
- **`MIN`/`MAX(time)` are correct only because times are stored as fixed-width
  UTC text** (`…000Z`). Change the format and the ordering breaks silently.
- **The report's three SELECTs are not one snapshot**, so a write between them
  can make the totals and the bands disagree. An explicit read transaction would
  fix it.
- **A database failure is a generic 500 `internal_error`.** It is in the
  envelope, but it has no specific code and no test.
- **Test fixtures are copied** between `test_events.py` and `test_summary.py`;
  they belong in `tests/conftest.py`.
- **`meta.duration_ms`** covers one upstream call on `/v1/events` and two on
  `/v1/events/summary`. It never includes the SQLite write.
- **Running pytest concurrently in one checkout corrupts the coverage report**
  (shared `.coverage` file). Set `COVERAGE_FILE` per run in CI.
- **Starlette warns that `TestClient` on `httpx` is deprecated** in favour of
  `httpx2`.

## What I would do with more time

- USGS client: honour `Retry-After`; use a per-attempt timeout that is the time
  left before the deadline (today one hung request can take up to httpx's 5 s
  default); map unexpected statuses (3xx, 401) to `upstream_protocol_error`
  instead of `upstream_unavailable`.
- Tests for 429-then-200 recovery, an XML 400 body and a malformed feature.

## AI usage

AI work runs in [T3 Code](https://github.com/pingdotgg/t3code), a GUI for coding
agents, driving Claude Code (Claude Opus 5.5). "Claude Code" in the table below
means that setup.

| Part                                                                                               | AI-assisted or manual                                                                                     | Tool                                   | Notes                                                                                       |
| -------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- | -------------------------------------- | ------------------------------------------------------------------------------------------- |
| Project scaffold (`flake.nix`, `pyproject.toml`, CI, tooling)                                      | Generated from my own copier template [postmodern-python](https://github.com/jakob1379/postmodern-python) | copier                                 | Set up before the task arrived                                                              |
| Agent config (`AGENTS.md`, `docs/agents/`)                                                         | AI-assisted                                                                                               | Claude Code                            | Set up before the task arrived                                                              |
| Task PDF → `.scratch/usgs-gateway/spec.md` + tickets                                               | AI-assisted                                                                                               | Claude Code                            | Transcribed from the PDF, split into 7 tickets, reviewed by me                              |
| Agent guidelines (`docs/agents/parallel-work.md`)                                                  | AI-assisted                                                                                               | Claude Code                            | Waves, file ownership, subagent brief                                                       |
| Upstream probe (spec §1 "Observed upstream behavior")                                              | AI-assisted                                                                                               | Claude Code                            | curl against live USGS; found `/count` honours `limit`, `jsonerror` 400 arrives as HTTP 200 |
| Ticket 01: app skeleton (`app.py`, `errors.py`, `middleware.py`, `server.py`, `tests/test_app.py`) | AI-assisted                                                                                               | Claude Code subagent                   | From ticket + coordinator brief                                                             |
| Ticket 02: query params (`params.py`, `tests/test_params.py`)                                      | AI-assisted                                                                                               | Claude Code subagent                   | Coordinator switched `EventQuery` to a pydantic BaseModel                                   |
| Code review queue (`.scratch/usgs-gateway/reviews/`)                                               | AI-assisted                                                                                               | Gemini 4 Neon (medium) via T3 Code     | Independent reviewer, different model                                                       |
| Ticket 03: USGS client (`usgs.py`, `tests/test_usgs_client.py`)                                    | AI-assisted                                                                                               | Claude Code subagent                   | Cut to minimal scope on my instruction                                                      |
| Ticket 04: `/v1/events` + SQLite store (`routes/events.py`, `store.py`, `tests/test_events.py`)    | AI-assisted                                                                                               | Claude Code subagent                   | Coordinator removed the duplicate `EventQuery.echo()`                                       |
| Ticket 05: `/v1/events/summary` (`routes/summary.py`, `tests/test_summary.py`)                     | AI-assisted                                                                                               | Claude Code subagent                   | Coordinator merged the duplicated time serializer into `usgs.UtcMillis`                     |
| Ticket 06: `/v1/report` (`routes/report.py`, `tests/test_report.py`)                               | AI-assisted                                                                                               | Claude Code subagent                   | Band names and half-open band edges were AI choices                                         |
| README rewrite                                                                                     | AI-assisted                                                                                               | Claude Code                            | Run, endpoints, layout, tests                                                               |
| Slide deck (`slides/`)                                                                             | AI-assisted                                                                                               | Claude Code (separate Opus 5.5 thread) | Built in passes from NOTES, tickets, reviews and test output                                |
