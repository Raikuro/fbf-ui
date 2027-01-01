# Handoff

Where things stand now. The coordinator rewrites this file at the end of each block and
always before stopping. It holds one current state, not a log: Git keeps earlier ones.

- **Done last:** the service moved to the folder `api` of `fbf-core` (card 054 there). Before, every statement of the documents was checked (card 055 of `fbf-core`), the UI works without Core, and the CSV
  of a rate search has its portfolio and horizon.
- **In progress:** nothing.
- **Waiting for the owner:** card 013, a look at the UI in real use, which
  the owner deferred.
- **Next step:** nothing approved. The order of work of the repositories is in
  `../fbf-core/docs/ROADMAP.md`.

## Known test failures

None.

## Environment notes

- Codex's sandbox cannot run the API or browser tests, so the coordinator runs them.
- The `.venv` and CI use Python 3.14, the only version that is tested. CI runs only for releases (D009).
- The browser tests need Playwright with Chromium.
- The UI needs `fbf-api` with its supervisor and its database. A rate search at `/optimize` takes about 6 s with 16 workers.
- The two integration tests need Docker and take about 18 s each.
