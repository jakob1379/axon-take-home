# axon-takehome

A small FastAPI gateway in front of the
[USGS earthquake API](https://earthquake.usgs.gov/fdsnws/event/1/). It validates
a narrow set of parameters, translates them to USGS's names, maps every upstream
failure to one error envelope, and stores what it fetched in SQLite for a
report.

Requires Python 3.13+ and [uv](https://docs.astral.sh/uv/).

## Run

```bash
uv run axon-takehome            # http://127.0.0.1:8000, set HOST/PORT to change
```

Or with Docker:

```bash
docker build -t axon-takehome .
docker run --rm -p 8000:8000 axon-takehome
```

Events are stored in `axon_takehome.sqlite3` in the working directory.

## Endpoints

| Endpoint                 | What it does                                                                                |
| ------------------------ | ------------------------------------------------------------------------------------------- |
| `GET /v1/events`         | Earthquakes matching the filters, in upstream order. Saves them.                            |
| `GET /v1/events/summary` | Total matches (`/count`) and the largest event (`/query`, by magnitude). Saves the largest. |
| `GET /v1/report`         | Aggregates over everything stored. No upstream calls.                                       |
| `GET /healthz`           | `{"status": "ok"}`. No I/O.                                                                 |

`count` in `/v1/events` is the number of events returned (at most `limit`), not
the number that match; `/v1/events/summary` gives the total.

The two data endpoints accept exactly `start`, `end`, `min_magnitude`, `limit`
and `order_by` (rules in `src/axon_takehome/params.py`). Anything else is a 422.

```bash
curl -s 'localhost:8000/v1/events?start=2024-01-01&end=2024-02-01&min_magnitude=7'
curl -s 'localhost:8000/v1/events/summary?start=2024-01-01&end=2024-02-01'
curl -s 'localhost:8000/v1/report'
curl -si 'localhost:8000/v1/events?offset=2' -H 'X-Request-ID: demo-1'   # 422 envelope, echoed ID
```

API docs come from FastAPI: Swagger UI at [`/docs`](http://127.0.0.1:8000/docs),
ReDoc at [`/redoc`](http://127.0.0.1:8000/redoc), and the schema at
[`/openapi.json`](http://127.0.0.1:8000/openapi.json).

Every 4xx and 5xx response is
`{"error": {"code", "message", "details", "request_id"}}`, and every response
carries `X-Request-ID`. `meta.duration_ms` measures the upstream call(s) only.

## Observability

The service logs to stdout. `observability/` runs it next to Grafana Alloy,
which reads the gateway container's logs through the Docker socket and ships
them to Loki; Grafana shows them.

```bash
docker compose -f observability/docker-compose.yml up --build
```

Dashboard: <http://localhost:3000/d/gateway> (requests/s by status, p50/p95/p99
latency by path, upstream errors by code, warning and error lines). Example
LogQL: `{service="gateway"} |= "axon_takehome.errors"`.

Local demos only: Grafana gives anonymous users the Admin role, and Alloy mounts
the Docker socket.

## Layout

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

## Tests and coverage

123 tests (76 module, 47 contract), all offline, at 97% line coverage. The run
fails below 80%.

```bash
uv run pytest        # prints the coverage report (term-missing)
uv run poe all       # format, lint, deptry, pyrefly, pytest
```

## Development

Common tasks are provided via Poe the Poet:

```bash
uv run poe fmt     # format with Ruff
uv run poe lint    # lint with Ruff
uv run poe deps    # check dependency declarations with Deptry
uv run poe check   # type-check with Pyrefly
uv run poe test    # run tests with Pytest
uv run poe all     # run all the above sequentially
```

### Nix dev shell

```bash
nix develop
```

Gives you `uv` (and anything else you add to `buildInputs`) without installing
it globally. With direnv, `use flake` in `.envrc` loads it automatically. The
inputs follow moving branches, so commit the `flake.lock` the first run writes —
otherwise two checkouts resolve different package sets.

### Git hooks

`nix develop` installs them and writes `.pre-commit-config.yaml` for you — it is
a symlink into the nix store, so edit the `hooks` block in `flake.nix` instead.
Run them on everything:

```bash
nix develop --command pre-commit run --all-files
```

The default set includes `betterleaks` for secret scanning and `skylos` for
dead-code detection (pre-push only, it scans `src` and `tests`).
`nix flake update` moves every hook tool at once.

## CI/CD

GitHub Actions workflows are included for:

- Pull requests (`pr.yml`): formatting, linting, dependency checks, type
  checking, and tests
- Security (`security.yml`), on every PR and weekly:
  - `zizmor` audits the workflows themselves (template injection, credential
    leakage, cache poisoning, unpinned actions)
  - `uv audit --locked` checks the locked dependencies against the PyPA advisory
    database
  - `trufflehog` sweeps git history and reports only _verified_ live credentials
- Releases (`release.yml`): PyPI trusted publishing plus an SPDX SBOM attached
  to the GitHub release

You can find them under .github/workflows in this repository.

**Commit your `uv.lock` before the first push.** Both `pr` and `security` refuse
to run against an unlocked dependency set — `uv run poe setup` generates the
lockfile.

Two conventions worth keeping:

- **Actions are pinned to commit SHAs.** Tags are mutable; force-pushing them to
  a credential stealer is how several 2026 supply-chain attacks worked.
  Dependabot updates the pins for you.
- **Permissions are least-privilege.** Every workflow declares
  `permissions: contents: read` at the top. Note a job-level `permissions:`
  block _replaces_ the workflow-level one rather than extending it, so a job
  needing more must restate the full set.

## License

This project is distributed under the terms of the LICENSE file included in this
repository.

## Origin

This project was generated from the “postmodern-python” Copier template
maintained by Jakob Stender Guldberg (@jakob1379):
https://github.com/jakob1379/postmodern-python, which builds on:

- postmodern-python by @carderne: https://github.com/carderne/postmodern-python
- Article: “Beyond Hypermodern: Python is easy now” —
  https://rdrn.me/postmodern-python/

This template keeps the same core tooling (uv, Ruff, Deptry, Pyrefly, Pytest)
with its defaults and optional extras (git hooks via git-hooks.nix with
betterleaks secret scanning, Docker).
