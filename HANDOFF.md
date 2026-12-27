# Handoff

Where things stand, newest entry first. The coordinator updates this file at the
end of each block and always before stopping. The entry format is in
[`docs/TEMPLATES.md`](docs/TEMPLATES.md).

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
  This repository has no CI workflow. The version is `0.1.0.dev0` (D008).
- **Next step:** P12 in [`docs/ROADMAP.md`](docs/ROADMAP.md).
