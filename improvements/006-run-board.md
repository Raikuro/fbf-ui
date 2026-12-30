# 006 - Add a Board of Runs

- **Status:** done
- **Version:** unassigned
- **Priority:** high
- **Created:** 2026-12-28
- **Related:** improvement 007; the `fbf-api` repository

## Motivation
Runs will be asynchronous, so the user needs one place to see them all, including those
started from the CLI.

## Proposal
Add a page that lists runs with their study, state, progress, start time, and duration.
From it the user can open a result, read an error, cancel, and resume. Before starting a
study, show its memory estimate and whether it will run in batches.

Batches are an internal detail: show one row for each run.

## Risks
- Frequent polling loads the server. Start with a request every few seconds, and change it only if measurements show a need.

## Tests
- Unit and integration tests against a test API.
- A browser test: start, follow, cancel, and resume a run.

## Acceptance criteria
- [x] Runs from the CLI and the UI appear on the same board
- [x] The board is still correct after a restart of the server

## Resolution
`/runs` is the board (D014), and the preview of `/study/edit` shows the memory and the batches. Checked with a real
`fbf-api`: a run from the CLI and one from the UI on the same board, before and after a restart of the server.
