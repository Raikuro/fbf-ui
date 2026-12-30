# Handoff

Where things stand now. The coordinator rewrites this file at the end of each block and
always before stopping. It holds one current state, not a log: Git keeps earlier ones.

- **Done last:** card 007. The UI is a client of `fbf-api`: it runs and stores nothing (ADR 002), and has no data
  directory (ADR 006). `/runs` replaces `/run` and `/persistence`. A rate search is one study (D011), and the results
  show one configuration at a time (D012).
- **In progress:** nothing.
- **Waiting for the owner:** a look at `/study/edit`, `/runs`, `/results`, and `/optimize` in real use, and approval of P13 and of card
  [009](improvements/009-local-requests-only.md).
- **Next step:** [006](improvements/006-run-board.md), the board of runs, over the page `/runs`. Follow the order of work of the
  repositories in `../fbf-core/docs/ROADMAP.md`. [003](improvements/003-run-api-data-dir-errors.md) has lost its object: no route takes
  a data directory.

## Known test failures

None.

## Environment notes

- Codex's sandbox cannot run the API or browser tests, so the coordinator runs them.
- The `.venv` uses Python 3.14. This repository has no CI workflow (D009).
- The browser tests need Playwright with Chromium and internet access, because Chart.js
  loads from a CDN.
- The UI needs `fbf-api` with its supervisor and its database. A rate search at `/optimize` takes about 6 s with 16 workers.
- The integration test needs Docker and takes about 15 s.
