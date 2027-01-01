# Visualization Catalog — fbf-ui

The charts the UI shows and those still to be built. Where their figures come from, and
what the UI may derive, is in [ADR 005](DECISIONS.md#adr-005-visualization-pipeline-architecture).

## Available

Each chart can be saved as an image or as its figures in CSV ([D016](DECISIONS.md#d016-export-a-run-with-what-repeats-it)).

### Results of a run, `/results/{run_id}`

One configuration at a time ([D012](DECISIONS.md#d012-show-one-configuration-at-a-time)).

| Chart | Question it answers | Axes | Data |
|---|---|---|---|
| Terminal wealth distribution (bars) | How much is left at the end? | minimum, P10, P25, median, P75, P90, maximum; EUR | `/statistics` |
| Failure timeline (bars) | When do failing cohorts run out? | month of failure; number of cohorts | `/statistics` |
| Trajectories (lines) | How does the portfolio evolve? | month; wealth of the cohorts with the lowest, median, and highest final wealth, and of a chosen one | `/trajectories/{cohort}` |
| Cohort × horizon heatmap | Which start months fail, and for how long a retirement? | start cohort and horizon; success or failure, with final wealth and failure month in the tooltip | `/cohort-grid` |
| Results by the market at the start (table) | How do the cohorts that start in each CAPE or drawdown range do? | group; cohorts; success rate; lowest, median, and highest final wealth; worst drawdown | `/results?start=...`, one condition per `start` |

A summary card shows the totals and the success rate. The results by the market at the start card groups the
cohorts of the selected configuration by CAPE or by the distance of the real equity index from its peak, with a
last row for all cohorts. Both market values are those of the start month.

### SWR optimization, `/optimize`

| Chart | Question it answers | Axes | Data |
|---|---|---|---|
| SWR sensitivity curve (lines) | Which withdrawal rate is safe? | withdrawal rate (%); success rate (%), for capital not depleted and for capital preserved, with the maximum rate of each | `/optimize/{run_id}/result` ([D011](DECISIONS.md#d011-a-rate-search-is-one-study-with-both-criteria)) |
| Terminal wealth histogram | What is left at a selected rate? | 20 equal bins of real EUR up to P95 and one open-ended bin (if P95 is 0, one for 0 and one for the rest); number of cohorts, with P10, P50, and P90 | `/optimize/{run_id}/distribution` |

### Comparator, `/compare`

From two to six configurations ([D015](DECISIONS.md#d015-compare-chosen-configurations)), with their figures in a table.

| Chart | Question it answers | Axes | Data |
|---|---|---|---|
| Success curve (lines) | How does the success rate depend on a parameter? | one numeric parameter; success rate (%), one line for each value of another | `/compare/curve` |
| Start months that differ (table) | Which start months fail in one configuration and not in another? | the configuration that fails; the one that does not | `/compare/start-months` |
| Wealth from one start month (lines) | How do the configurations evolve from the same month? | month; wealth of each configuration | `/runs/{id}/configurations/{index}/trajectories/{cohort}` |

## Not Built

| Visualization | Purpose | Needs |
|---|---|---|
| Valuation sensitivity (CAPE) | Failure probability and safe rate by CAPE at the start of retirement, as charts | The service gives both with `start`. The UI shows the success rate by CAPE, in a table of `/results`, and no safe rate |
| Equity glidepath analysis | Compare static allocations with changing ones, by safe rate, drawdown, and median wealth | results of several strategies |
