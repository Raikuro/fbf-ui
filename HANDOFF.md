# Handoff

Where things stand now. The coordinator rewrites this file at the end of each block and
always before stopping. It holds one current state, not a log: Git keeps earlier ones.

- **Done last:** card 006. `/runs` is a live board of every run, also those of the CLI, with pause, resume, and cancel
  (D014), and the page of a run has the same actions. The preview of `/study/edit` shows the memory and the batches.
- **In progress:** nothing.
- **Waiting for the owner:** a look at `/study/edit`, `/runs`, `/results`, and `/optimize` in real use, and approval of P13.
- **Next step:** [004](improvements/004-stale-page-texts.md), the texts of the pages, or
  [005](improvements/005-unused-chart-transformers.md), the unused charts. Follow the order of work of the
  repositories in `../fbf-core/docs/ROADMAP.md`.

## Known test failures

None.

## Environment notes

- Codex's sandbox cannot run the API or browser tests, so the coordinator runs them.
- The `.venv` uses Python 3.14. This repository has no CI workflow (D009).
- The browser tests need Playwright with Chromium and internet access, because Chart.js
  loads from a CDN.
- The UI needs `fbf-api` with its supervisor and its database. A rate search at `/optimize` takes about 6 s with 16 workers.
- The integration test needs Docker and takes about 15 s.
