# Visualization Catalog — fbf-ui

The charts the UI shows and those still to be built. Financial figures come from
`fbf-core`; the UI only groups, scales, and labels them
([ADR 005](DECISIONS.md#adr-005-visualization-pipeline-architecture)).

## Available

### Results of a run, `/results/{run_id}`

One configuration at a time ([D012](DECISIONS.md#d012-show-one-configuration-at-a-time)).

| Chart | Question it answers | Axes | Data |
|---|---|---|---|
| Terminal wealth distribution (bars) | How much is left at the end? | minimum, P10, P25, median, P75, P90, maximum; EUR | `/statistics` |
| Failure timeline (bars) | When do failing cohorts run out? | month of failure; number of cohorts | `/statistics` |
| Trajectories (lines) | How does the portfolio evolve? | month; wealth of the cohorts with the lowest, median, and highest final wealth, and of a chosen one | `/trajectories/{cohort}` |
| Cohort × horizon heatmap | Which start months fail, and for how long a retirement? | start cohort and horizon; success or failure, with final wealth and failure month in the tooltip | `/cohort-grid` |

A summary card shows the totals and the success rate.

### SWR optimization, `/optimize`

| Chart | Question it answers | Axes | Data |
|---|---|---|---|
| SWR sensitivity curve (lines) | Which withdrawal rate is safe? | withdrawal rate (%); success rate (%), for capital not depleted and for capital preserved, with the maximum rate of each | `/optimize/{run_id}/result` ([D011](DECISIONS.md#d011-a-rate-search-is-one-study-with-both-criteria)) |
| Terminal wealth histogram | What is left at a selected rate? | 20 equal bins of real EUR up to P95 and one open-ended bin; number of cohorts, with P10, P50, and P90 | `/optimize/{run_id}/distribution` |

## Not Built

| Visualization | Purpose | Needs | Phase |
|---|---|---|---|
| Multi-strategy comparison | Compare runs: trajectories, metric cards, differences between heatmaps | results of several runs | P13 |
| Valuation sensitivity (CAPE) | Failure probability and safe rate by CAPE at the start of retirement | CAPE per cohort from the dataset | unassigned |
| Equity glidepath analysis | Compare static allocations with changing ones, by safe rate, drawdown, and median wealth | results of several strategies | unassigned |
