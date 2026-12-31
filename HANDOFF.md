# Handoff

Where things stand now. The coordinator rewrites this file at the end of each block and
always before stopping. It holds one current state, not a log: Git keeps earlier ones.

- **Done last:** review of the architecture and of the documents.
- **In progress:** nothing.
- **Waiting for the owner:** approval of cards 016 and 018, and card 013, a look at the UI in real use, which
  the owner deferred.
- **Next step:** cards 017 and 015, approved. The order of work of the repositories is in
  `../fbf-core/docs/ROADMAP.md`.

## Known test failures

None.

## Environment notes

- Codex's sandbox cannot run the API or browser tests, so the coordinator runs them.
- The `.venv` uses Python 3.14, while CI uses 3.13 and runs only for releases (D009).
- The browser tests need Playwright with Chromium and internet access, because Chart.js
  loads from a CDN.
- The UI needs `fbf-api` with its supervisor and its database. A rate search at `/optimize` takes about 6 s with 16 workers.
- The two integration tests need Docker and take about 18 s each.
