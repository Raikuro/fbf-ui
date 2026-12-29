# Handoff

Where things stand now. The coordinator rewrites this file at the end of each block and
always before stopping. It holds one current state, not a log: Git keeps earlier ones.

- **Done last:** the study form keeps every setting of the YAML it loads, and refuses an edit
  that it cannot apply (ADR 004). The 14 studies of Core give the same configuration and unit
  count through the form as in Core. The last completed phase is P12, the charts at
  `/optimize` (D011).
- **In progress:** nothing.
- **Waiting for the owner:** a look at `/study/edit` and `/optimize` in real use, and approval of P13. Every open
  card is approved.
- **Next step:** [007](improvements/007-api-client.md) can start: `fbf-api` exists. A search is
  a study with a grid of rates (`fbf-api` D006). Follow the order of work of the
  repositories in `../fbf-core/docs/ROADMAP.md`. P13 and P14 wait until
  [007](improvements/007-api-client.md) is done, so that they use the new API.

## Known test failures

None.

## Environment notes

- Codex's sandbox cannot run the API or browser tests, so the coordinator runs them.
- The `.venv` uses Python 3.14. This repository has no CI workflow (D009).
- The browser tests need Playwright with Chromium and internet access, because Chart.js
  loads from a CDN.
- Datasets must be under the directory where the server starts. To use
  `fbf-core/data/inputs/ern`, start it from the folder that contains `fbf-core`.
- A default run at `/optimize` takes about 70 s.
- `/study/edit` builds the whole plan on every validation: `ern_success_grid_2016.yaml`, with 6.6
  million units, takes more than a minute.
