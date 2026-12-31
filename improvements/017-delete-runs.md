# 017 - Delete Runs

- **Status:** approved
- **Version:** unassigned
- **Priority:** medium
- **Created:** 2026-12-31
- **Related:** `fbf-api` 008

## Motivation

`fbf-api` can delete a run, but the interface has no way to ask for it.

## Proposal

A button on a run that has ended, with a confirmation. If a run of the board is deleted between two pages, read the list again.

## Acceptance criteria

- [ ] The button deletes the run and returns to the board
- [ ] A run that is not active is the only one with the button
