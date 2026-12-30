# Handoff

Where things stand now. The coordinator rewrites this file at the end of each block and
always before stopping. It holds one current state, not a log: Git keeps earlier ones.

- **Done last:** card 004. No page announces a finished feature as future. `/study` redirects to `/study/edit`, which
  loads a study from a file, a path of the server, or pasted YAML, and `/results` redirects to `/runs`.
- **In progress:** nothing.
- **Waiting for the owner:** a look at `/study/edit`, `/runs`, `/results/{id}`, and `/optimize` in real use, and approval
  of P13.
- **Next step:** [005](improvements/005-unused-chart-transformers.md), the unused charts. Follow the order of work of
  the repositories in `../fbf-core/docs/ROADMAP.md`.

## Known test failures

None.

## Environment notes

- Codex's sandbox cannot run the API or browser tests, so the coordinator runs them.
- The `.venv` uses Python 3.14. This repository has no CI workflow (D009).
- The browser tests need Playwright with Chromium and internet access, because Chart.js
  loads from a CDN.
- The UI needs `fbf-api` with its supervisor and its database. A rate search at `/optimize` takes about 6 s with 16 workers.
- The integration test needs Docker and takes about 15 s.
