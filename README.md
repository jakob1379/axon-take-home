# axon-takehome

A small FastAPI gateway in front of the
[USGS earthquake API](https://earthquake.usgs.gov/fdsnws/event/1/). It validates
a narrow set of parameters, translates them to USGS's names, maps every upstream
failure to one error envelope, and stores what it fetched in SQLite for a
report.

Requires Python 3.13+ and [uv](https://docs.astral.sh/uv/).

## Run

```bash
uv sync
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

The two data endpoints accept exactly `start`, `end`, `min_magnitude`, `limit`
and `order_by` (see `.scratch/usgs-gateway/spec.md` §2). Anything else is a 422.

```bash
curl -s 'localhost:8000/v1/events?start=2024-01-01&end=2024-02-01&min_magnitude=7'
curl -s 'localhost:8000/v1/events/summary?start=2024-01-01&end=2024-02-01'
curl -s 'localhost:8000/v1/report'
curl -si 'localhost:8000/v1/events?offset=2' -H 'X-Request-ID: demo-1'   # 422 envelope, echoed ID
```

Every non-2xx response is
`{"error": {"code", "message", "details", "request_id"}}`, and every response
carries `X-Request-ID`. `meta.duration_ms` measures the upstream call(s) only.

## Layout

```text
src/axon_takehome/
  app.py            create_app(): wires dependencies (HTTP client, clock, timer, sleep, db path) onto app.state
  errors.py         ApiError and the handlers that render the error envelope
  middleware.py     X-Request-ID middleware and the logging filter
  params.py         EventParams (raw query) -> EventQuery (validated, defaults resolved, upstream mapping)
  usgs.py           UsgsClient: retries, deadline, upstream -> ApiError mapping; Event model
  store.py          SQLite: connect(), save_events()
  routes/           events.py, summary.py, report.py
  server.py         uvicorn entrypoint
tests/              one file per module, offline: httpx.MockTransport, fake clock/timer/sleep
.scratch/usgs-gateway/
  spec.md           the task, plus observed upstream behavior
  issues/           the tickets the work was split into
  reviews/          independent code review findings and their resolutions
NOTES.md            decisions, AI usage, next steps
```

## Tests and coverage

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
with sensible defaults and optional extras (git hooks via git-hooks.nix with
betterleaks secret scanning, Docker, Zensical).
