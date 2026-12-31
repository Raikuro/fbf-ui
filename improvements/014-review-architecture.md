# 014 - Review the Architecture and Its Weak Points

- **Status:** done
- **Version:** unassigned
- **Priority:** medium
- **Created:** 2026-12-31
- **Related:** `fbf-core` 048, `fbf-cli` 011, `ARCHITECTURE.md`

## Motivation

The owner asked for it on 2026-12-31. These are places to look at, not confirmed defects.

## Proposal

Review the interface against its boundaries. Each confirmed weak point becomes a card or a decision. Start with:

- `static/js/compare.js` has 987 lines, more than any other file here, and no linter or type checker reads the JavaScript.
- `orchestration/api_client.py` repeats the client of `fbf-cli` (its card 011).
- `compare_service.py` and `run_service.py` have more than 500 lines each. Check whether they calculate something that
  belongs to Core or to the service.
- Chart.js loads from a CDN, so the charts need the internet.

## Acceptance criteria

- [x] Each point above is confirmed with evidence, or discarded with the reason
- [x] Each confirmed one has a card or a decision

## Resolution

Reviewed on 2026-12-31. Confirmed: unused statistics, with the development mode (card 015), and Chart.js from a CDN (016).
Discarded: a linter for the JavaScript, a shared client (ADR 002), and moving the calculations of `compare_service.py`,
which only selects, groups, and sorts.
