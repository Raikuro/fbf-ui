# Handoff

Where things stand, newest entry first. The coordinator updates this file at the
end of each block and always before stopping. The entry format is in
`../superagente-web/docs/TEMPLATES.md`.

## 2026-12-28: P12 complete

- **Done:** P12, the SWR and capital preservation charts at `/optimize` (D011,
  [improvement 002](improvements/002-p12-swr-and-preservation-charts.md)).
  `fbf-core` did not change.
- **In progress:** nothing.
- **Waiting for the owner:** a look at `/optimize` in real use; approval of
  [improvement 003](improvements/003-run-api-data-dir-errors.md) (`/api/v1/run`
  exposes server paths in errors) and of P13.
- **Environment notes:** a default run takes about 70 s. Datasets must be under
  the directory where the server starts, so start it from the folder that
  contains `fbf-core` to use `fbf-core/data/inputs/ern`. Codex's sandbox cannot
  run the API or browser tests, so the coordinator runs them.
- **Next step:** P13 in [`docs/ROADMAP.md`](docs/ROADMAP.md), once approved.

## 2026-12-28: general instructions moved out

- **Done:** the workflow, templates, and agent CLI guide now live only in the
  private repository `superagente-web` (D010). No product code changed.
- **In progress:** nothing.
- **Waiting for the owner:** as in the entry below.
- **Environment notes:** `superagente-web` must be cloned next to this repository.
- **Next step:** as in the entry below.

## 2026-12-27: implementation moves to external agent CLIs

- **Done:** Claude Code coordinates and free-tier CLIs implement (D008). Routing,
  commands, and limits are in `../superagente-web/docs/AGENT_CLIS.md`. GitHub
  Discussions are enabled. No product code changed.
- **In progress:** nothing.
- **Waiting for the owner:** approval to start P12.
- **Environment notes:** quotas are in `../AGENT_AVAILABILITY.md`, outside Git.
  Read it before calling any implementer. The notes in the entry below still
  apply.
- **Next step:** as in the entry below.

## 2026-12-27: workflow adopted, gate passing on `main`

- **Done:** the shared agent workflow (D007) and the P11 test fixtures
  ([improvement 001](improvements/001-p11-fixture-schema-drift.md)). The full gate
  passes, browser tests included. Phases P0 to P11 are complete. This file
  replaces `CURRENT_STATE.md`; its P11 detail remains in git history and in
  [`docs/P11_DESIGN_REPORT.md`](docs/P11_DESIGN_REPORT.md).
- **In progress:** nothing.
- **Waiting for the owner:** approval to start P12.
- **Environment notes:** the `.venv` uses Python 3.14. The browser tests need
  Playwright with Chromium and internet access, because Chart.js loads from a CDN.
  This repository has no CI workflow. The version is `0.1.0.dev0` (D009).
- **Next step:** P12 in [`docs/ROADMAP.md`](docs/ROADMAP.md).
