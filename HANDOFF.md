# Handoff

Where things stand now. The coordinator rewrites this file at the end of each block and
always before stopping. It holds one current state, not a log: Git keeps earlier ones.

- **Done last:** redundant tests removed, and documentation reduced to the current state
  with rules against unbounded growth (`AGENTS.md`, Documentation). No product code
  changed. The last completed phase is P12, the charts at `/optimize` (D011).
- **In progress:** nothing.
- **Waiting for the owner:** a look at `/optimize` in real use; approval of the open
  [improvements](improvements/README.md) and of P13.
- **Next step:** follow the order of work of the three repositories in
  `../fbf-core/docs/ROADMAP.md`. P13 and P14 wait until
  [007](improvements/007-api-client.md) is done, so that they use the new API.

## Known test failures

None.

## Environment notes

- `superagente-web` must be cloned next to this repository.
- Quotas are in `../AGENT_AVAILABILITY.md`, outside Git. Read it before calling any
  implementer. Codex's sandbox cannot run the API or browser tests, so the coordinator
  runs them.
- The `.venv` uses Python 3.14. This repository has no CI workflow (D009).
- The browser tests need Playwright with Chromium and internet access, because Chart.js
  loads from a CDN.
- Datasets must be under the directory where the server starts. To use
  `fbf-core/data/inputs/ern`, start it from the folder that contains `fbf-core`.
- A default run at `/optimize` takes about 70 s.
