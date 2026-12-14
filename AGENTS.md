# axon-takehome

AXON Networks Python Engineer take-home. 3-hour time box from receipt of the
task.

## Ground rules

- Graded on approach, code quality, clear structure and error handling, not
  feature count.
- Every AI-assisted vs hand-written part is logged in `NOTES.md` as it happens,
  not reconstructed at the end.
- The author must be able to explain every line submitted. Prefer small,
  readable code over clever code.
- Done means `uv run poe all` passes (format, lint, deptry, pyrefly, pytest).
- Type checker and language server is Pyrefly (`uv run pyrefly check`, LSP via
  the `pyrefly-lsp` plugin in `.claude/plugins-local`). Do not use ty, mypy or
  pyright.

## Agent skills

### Issue tracker

Issues live as local markdown files under `.scratch/<feature>/`. See
`docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`,
`ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root, created lazily.
See `docs/agents/domain.md`.
