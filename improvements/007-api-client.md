# 007 - Use fbf-api to Run Studies

- **Status:** done
- **Version:** unassigned
- **Priority:** high
- **Created:** 2026-12-28
- **Resolution:** commits of the branch `v0.1-api-client`
- **Related:** improvement 006; fbf-api D006; fbf-core improvement 019

## Motivation
The UI runs studies in threads of its own server. A restart loses the state of every run.
`ExecutionService` also joins all the slices of a run in memory and never removes finished
results, so memory grows with use. Its database is not the one that the CLI uses.

## Proposal
Replace the execution and persistence services with a client of `fbf-api`. Sending a study
returns its UUID at once, and the pages read the state of that UUID. Move the
background withdrawal-rate optimization there too. Show trajectories for one configuration
at a time, because they will be calculated on request.

## Risks
- The result pages change how they load their data. Coordinate with improvement 005.
- P13 and P14 of the roadmap should be built on the new API, not on the current services.

## Tests
- Unit and integration tests against a test API.
- The existing browser tests of the result page.

## Acceptance criteria
- [x] The UI server keeps no runs or results in memory
- [x] The UI does not open a database
- [x] ADR 002 says that the UI depends on `fbf-api`, not directly on Core
- [x] ADR 003 and ADR 005 no longer include a local SQLite database
- [x] ADR 006 gives data the identity that fbf-core improvement 014 defines
- [x] D011 no longer keeps results in the memory of the server
