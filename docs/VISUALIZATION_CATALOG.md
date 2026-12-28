# Visualization Catalog — fbf-ui

The charts the UI shows and those still to be built. Financial figures come from
`fbf-core`; the UI only groups, scales, and labels them
([ADR 005](DECISIONS.md#adr-005-visualization-pipeline-architecture)).

## Available

### Stored result, `/results/{result_id}`

| Chart | Question it answers | Axes | Data |
|---|---|---|---|
| Terminal wealth distribution (bars) | How much is left at the end? | minimum, P10, P25, median, P75, P90, maximum; EUR | `/statistics` |
| Failure timeline (bars) | When do failing cohorts run out? | month of failure; number of units | `/statistics` |
| Aggregate trajectory (lines) | How does the portfolio evolve? | month; portfolio value percentiles | `/trajectory` |
| Cohort × horizon heatmap | Which start months fail, and for how long a retirement? | start cohort and horizon; success or failure, with final wealth and failure month in the tooltip | `/parameters`, `/cohort-grid` ([D012](DECISIONS.md#d012-show-one-parameter-set-at-a-time-in-the-cohort-heatmap)) |

A summary card shows the totals and the success rate.

### SWR optimization, `/optimize`

| Chart | Question it answers | Axes | Data |
|---|---|---|---|
| SWR sensitivity curve (lines) | Which withdrawal rate is safe? | withdrawal rate (%); success rate (%), for capital not depleted and for capital preserved, with the maximum rate of each | `/optimize/{job_id}/result` ([D011](DECISIONS.md#d011-judge-swr-and-capital-preservation-with-cores-verdicts)) |
| Terminal wealth histogram | What is left at a selected rate? | 20 equal bins of real EUR up to P95 and one open-ended bin; number of cohorts, with P10, P50, and P90 | `/optimize/{job_id}/distribution` |

## Not Built

| Visualization | Purpose | Needs | Phase |
|---|---|---|---|
| Multi-strategy comparison | Compare stored experiments: trajectories, metric cards, differences between heatmaps | stored results of several experiments | P13 |
| Valuation sensitivity (CAPE) | Failure probability and safe rate by CAPE at the start of retirement | CAPE per cohort from the dataset | unassigned |
| Equity glidepath analysis | Compare static allocations with changing ones, by safe rate, drawdown, and median wealth | results of several strategies | unassigned |
