# 012 - Small End-to-End Tests of the Whole Flow (P15)

- **Status:** done
- **Version:** unassigned
- **Priority:** medium
- **Created:** 2026-12-30
- **Related:** D015, D016

## Motivation

`fbf-core` checks the figures with the studies of the articles. The browser tests of the UI use a fake service, and
`tests/integration/test_real_service.py` uses the real one without a browser. No test goes through the browser, the UI,
the service, and the database together, and no real run ever fails in the tests of the UI.

## Decided by the owner (2026-12-30)

The large executions stay in `fbf-core`. Here there are only small ones, for the complete flow and its errors.

## Proposal

One file, `tests/integration/test_real_browser.py`, with a browser and a real service. It shares the fixture of
`test_real_service.py`. Each study has at most a few hundred simulations.

| Flow | What it checks |
|---|---|
| Load a YAML, preview, run, results | The figures on the page are those of the service |
| Compare two configurations (D015) | The table has the figures of each results page |
| Export and load again (D016) | The new run has the same `definition_hash` |
| A study that the service refuses | The message of the service is on the page, and no run is created |
| A study that fails while it runs, such as one with annual withdrawals | The run is `failed`, its reason is shown, and there is no link to results |
| Cancel a run | The run is `cancelled` and has no results |
| The service stops while the page follows a run | The page says it, and goes on when the service is back |

The figures are compared with the answers of the service, not with fixed numbers.

## Risks

- A test that depends on time can fail at random. It waits for a state, never for a number of seconds.

## Acceptance criteria

- [x] Each flow of the table has a test
- [x] The file takes less than a minute
- [x] It runs in CI: the workflow requires that the file was not skipped. Its first run will be at the next release

## Resolution

The seven flows are tested in 18 s. A loan above its maximum LTV does not fail the run, only its simulations (D023 of
Core), so the run that fails has annual withdrawals.
