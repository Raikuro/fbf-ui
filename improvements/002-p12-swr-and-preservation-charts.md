# 002 - P12 SWR and Preservation Charts

- **Status:** done
- **Version:** 0.1
- **Priority:** not set
- **Created:** 2026-12-28
- **Related:** D011

## Motivation

P12 adds an SWR curve with depletion and capital preservation success rates,
maximum safe rates, and a terminal wealth distribution for a selected rate.

## Proposal

Use Core's verdicts and SWR solver for the curve and safe rates. Show a terminal
wealth histogram with percentiles for a selected grid rate.

## Risks

Runs take about a minute by default and results are held in memory.

## Tests

The API and browser tests cover the P12 flow and ERN data.

## Acceptance criteria

- [x] API matches Core on the ERN data.
- [x] The page says when no rate qualifies or the range maximum does.
- [x] Invalid input and paths outside the workspace are rejected.
- [x] Cancelling leaves no partial result.
- [x] Loading, empty and error states, keyboard and narrow and wide screens are tested in a browser.
- [x] The full gate passes.
- [x] Decision recorded.
