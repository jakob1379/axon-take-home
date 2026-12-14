<p align="center">
  <img src=".github/assets/hero.svg" alt="USGS Gateway: a small FastAPI gateway in front of the USGS earthquake API" width="100%">
</p>

<p align="center">
  Strict inputs, one error envelope, and a report served from what was fetched.
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#endpoints">Endpoints</a> ·
  <a href="#error-contract">Error contract</a> ·
  <a href="#tests">Tests</a> ·
  <a href="NOTES.md">Design notes</a>
</p>

## Quick start

Requires Python 3.13+ and [uv](https://docs.astral.sh/uv/).

```bash
uv run axon-takehome            # http://127.0.0.1:8000, set HOST/PORT to change
```

```bash
curl -s 'localhost:8000/v1/events?start=2024-01-01&end=2024-02-01&min_magnitude=7'
curl -s 'localhost:8000/v1/events/summary?start=2024-01-01&end=2024-02-01'
curl -s 'localhost:8000/v1/report'
curl -si 'localhost:8000/v1/events?offset=2' -H 'X-Request-ID: demo-1'   # 422 envelope, echoed ID
```

Interactive docs: Swagger UI at [`/docs`](http://127.0.0.1:8000/docs), ReDoc at
[`/redoc`](http://127.0.0.1:8000/redoc), schema at
[`/openapi.json`](http://127.0.0.1:8000/openapi.json).

<details>
<summary>Run with Docker</summary>

```bash
docker build -t axon-takehome .
docker run --rm -p 8000:8000 axon-takehome
```

</details>

## How it works

<p align="center">
  <img src=".github/assets/flow.svg" alt="Request flow: the client calls the gateway, which validates and translates the query, calls the USGS API with retries and a deadline, maps failures to one error envelope, and stores the events in SQLite; the report endpoint reads only from SQLite" width="100%">
</p>

- **Validate, then translate.** Only five query parameters are accepted. They
  are checked before any upstream call and renamed to USGS's names.
- **Call USGS carefully.** Up to 3 attempts, with 0.5 s then 1 s backoff. No
  retry starts after 10 s, but an attempt already in flight is not cut off
  (httpx's default 5 s timeout bounds it). Only 429, 5xx and connection failures
  are retried.
- **One error shape.** Every upstream failure becomes the same JSON envelope,
  never a 500.
- **Store what was fetched.** Events are upserted by `id` into
  `axon_takehome.sqlite3` in the working directory. `/v1/report` reads only from
  there.

## Endpoints

| Endpoint                 | What it does                                                                                |
| ------------------------ | ------------------------------------------------------------------------------------------- |
| `GET /v1/events`         | Earthquakes matching the filters, in upstream order. Saves them.                            |
| `GET /v1/events/summary` | Total matches (`/count`) and the largest event (`/query`, by magnitude). Saves the largest. |
| `GET /v1/report`         | Aggregates over everything stored. No upstream calls.                                       |
| `GET /healthz`           | `{"status": "ok"}`. No I/O.                                                                 |

The two data endpoints accept exactly these parameters. Anything else is a 422.

| Parameter       | Default        | Accepts                                                  |
| --------------- | -------------- | -------------------------------------------------------- |
| `start`         | `end` − 7 days | a date (`2024-01-01`) or a datetime with a timezone      |
| `end`           | now            | same as `start`; must be after it, at most 90 days later |
| `min_magnitude` | `4.5`          | −1 to 10                                                 |
| `limit`         | `20`           | 1 to 200                                                 |
| `order_by`      | `time`         | `time`, `time-asc`, `magnitude`, `magnitude-asc`         |

The summary accepts `limit` and `order_by` but ignores both: it always asks for
the single largest event, and `/count` takes neither.

`count` in `/v1/events` is the number of events returned (at most `limit`), not
the number that match; `/v1/events/summary` gives the total.

## Error contract

Every 4xx and 5xx response has one shape, and every response carries
`X-Request-ID`:

```json
{
  "error": {
    "code": "upstream_unavailable",
    "message": "USGS is unavailable.",
    "details": {},
    "request_id": "9b1c…"
  }
}
```

| USGS response                      | Status          | `error.code`              |
| ---------------------------------- | --------------- | ------------------------- |
| 200 with a valid FeatureCollection | 200             | —                         |
| 204, or 200 with no features       | 200, `count: 0` | —                         |
| 400 (text or JSON body)            | 422             | `invalid_query_parameter` |
| 404                                | 404             | `not_found`               |
| 429, 5xx or no connection          | 502             | `upstream_unavailable`    |
| Timeout or deadline exceeded       | 504             | `upstream_timeout`        |
| Body that does not decode or parse | 502             | `upstream_protocol_error` |

Anything unexpected inside the gateway, such as a database error, is a 500
`internal_error` in the same envelope.

`meta.duration_ms` measures the upstream call(s) only.

## Tests

91 tests (44 module, 47 contract), all offline, at 98% line coverage. The run
fails below 80%.

- **Module tests** (`tests/test_*.py`) drive the app through `TestClient` with
  `httpx.MockTransport` and a fake clock, timer and sleep.
- **Contract tests** (`tests/contract/`) were written blind, from the spec and
  an interface sheet, by a different model family. See [NOTES.md](NOTES.md).

```bash
uv run pytest        # prints the coverage report (term-missing)
uv run poe all       # format, lint, deptry, pyrefly, pytest
```

## More

<details>
<summary><b>Observability</b>: request logs in Grafana</summary>

The service logs one line per request to stdout. `observability/` runs it next
to Grafana Alloy, which reads the gateway container's logs through the Docker
socket and ships them to Loki; Grafana shows them.

```bash
docker compose -f observability/docker-compose.yml up --build
```

Dashboard: <http://localhost:3000/d/gateway> (requests/s by status, p50/p95/p99
latency by path, upstream errors by code, warning and error lines). Example
LogQL: `{service="gateway"} |= "axon_takehome.errors"`.

Local demos only: Grafana gives anonymous users the Admin role, and Alloy mounts
the Docker socket.

</details>

<details>
<summary><b>Layout</b>: where each concern lives</summary>

```text
src/axon_takehome/
  app.py            create_app(): wires dependencies (HTTP client, clock, timer, sleep, db path) onto app.state
  errors.py         ApiError, the handlers that render the error envelope, the 5xx warning log
  middleware.py     X-Request-ID middleware, the per-request access log line, the logging filter
  params.py         EventParams (raw query) -> EventQuery (validated, defaults resolved, upstream mapping)
  usgs.py           UsgsClient: retries, deadline, upstream -> ApiError mapping; Event model
  store.py          SQLite: save_events(), read_report() and the report models
  routes/           events.py, summary.py, report.py
  server.py         uvicorn entrypoint and log format
tests/              module tests, offline: httpx.MockTransport, fake clock/timer/sleep
  contract/         blind tests written from the spec and an interface sheet, by a different model family
observability/      local log demo: Docker Compose with Alloy, Loki and Grafana
slides/             presentation deck (Marp)
NOTES.md            decisions, AI usage, next steps
```

</details>

<details>
<summary><b>Development</b>: tasks, Nix dev shell, git hooks</summary>

Common tasks run through Poe the Poet:

```bash
uv run poe fmt     # format with Ruff
uv run poe lint    # lint with Ruff
uv run poe deps    # check dependency declarations with Deptry
uv run poe check   # type-check with Pyrefly
uv run poe test    # run tests with Pytest
uv run poe all     # run all the above sequentially
```

`nix develop` gives you `uv` without installing it globally. With direnv,
`use flake` in `.envrc` loads it automatically. The inputs follow moving
branches, so commit the `flake.lock` the first run writes; otherwise two
checkouts resolve different package sets.

`nix develop` also installs the git hooks and writes `.pre-commit-config.yaml`.
That file is a symlink into the nix store, so edit the `hooks` block in
`flake.nix` instead. Run them on everything:

```bash
nix develop --command pre-commit run --all-files
```

The default set includes `betterleaks` for secret scanning and `skylos` for
dead-code detection (pre-push only, it scans `src` and `tests`).
`nix flake update` moves every hook tool at once.

</details>

<details>
<summary><b>CI/CD</b>: GitHub Actions workflows</summary>

- **Pull requests** (`pr.yml`): formatting, linting, dependency checks, type
  checking, and tests.
- **Security** (`security.yml`), on every PR and weekly:
  - `zizmor` audits the workflows themselves (template injection, credential
    leakage, cache poisoning, unpinned actions).
  - `uv audit --locked` checks the locked dependencies against the PyPA advisory
    database.
  - `trufflehog` sweeps git history and reports only _verified_ live
    credentials.
- **Releases** (`release.yml`): PyPI trusted publishing plus an SPDX SBOM
  attached to the GitHub release.

`pr.yml` (`uv sync --locked`) and the `deps` job of `security.yml`
(`uv audit --locked`) refuse an unlocked dependency set, so commit `uv.lock`;
`uv sync` writes it.

Two conventions worth keeping:

- **Actions are pinned to commit SHAs.** Tags are mutable, so a moved tag can
  ship different code; a SHA cannot move. Dependabot updates the pins for you.
- **Permissions are least-privilege.** Every workflow declares
  `permissions: contents: read` at the top. A job-level `permissions:` block
  _replaces_ the workflow-level one rather than extending it, so a job that
  needs more must restate the full set.

</details>

## License and origin

Distributed under the terms of the [LICENSE](LICENSE) file. Generated from the
[postmodern-python](https://github.com/jakob1379/postmodern-python) Copier
template by Jakob Stender Guldberg (@jakob1379), which builds on
[postmodern-python](https://github.com/carderne/postmodern-python) by @carderne
and the article
[Beyond Hypermodern: Python is easy now](https://rdrn.me/postmodern-python/).
