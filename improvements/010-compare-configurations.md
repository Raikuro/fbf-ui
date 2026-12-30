# 010 - Compare Configurations and Runs (P13)

- **Status:** done
- **Version:** unassigned
- **Priority:** high
- **Created:** 2026-12-30
- **Related:** ADR 005, D012; `fbf-api` 006; `fbf-cli` 010

## Motivation

`/compare` is an empty page. The results page shows one configuration at a time (D012), so the user has to remember
the figures of one to compare it with another.

The articles that the studies reproduce compare configurations in these ways (review of 2026-12-30):

| Comparison | Articles |
|---|---|
| Table of success rates, one row or column for each parameter | Parts 1, 2, 42 |
| Success or failure rate as a function of one parameter, one line for each other one | Parts 2, 3, 19 |
| The same start months under a few strategies | Parts 1, 2, 19 |
| Wealth over time from one start month under a few strategies | Parts 49, 52 |
| The same comparisons, only for the start months with a high or low CAPE | Parts 3, 19, 20, 42 |

## Proposal

The user chooses from two to six configurations, of one completed run or of several. The choice is in the URL, so the
comparison can be opened again. `/runs` and `/results/{id}` link to it.

1. **Table:** one column for each configuration, with only the parameters that differ, the simulations, the success rate,
   the lowest, median, and highest final wealth, and the drawdowns of `fbf-api` 006.
2. **Success curve:** the success rate as a function of one numeric parameter, one line for each value of another. It uses
   every configuration of one run, not only the chosen ones.
3. **Start months that differ:** how many start months fail in one configuration and not in another, and which. Only
   the start months that both have are counted.
4. **Trajectories:** the wealth of every chosen configuration from one start month.

The table and the curve come first, because they need only `/runs/{uuid}/results`.

The page warns when the runs differ in the data, the version of Core, the initial capital, or the start months, and
refuses a comparison of different currencies.

Not included: the comparison by CAPE. The service does not give the CAPE of a start month. It is in the
[catalog](../docs/VISUALIZATION_CATALOG.md#not-built), without a version.

## Risks

- The simulations of one configuration are about 2,000, so six are cheap to read. Those of a whole run are not, and the
  page never asks for them.
- The UI does not calculate financial figures (ADR 005). A missing one is added to `fbf-api`.

## Tests

Unit tests of the figures and the warnings, and browser tests with the fake service. The real flow is in card 012.

## Acceptance criteria

- [x] Two configurations of one run, and two of different runs, can be compared
- [x] The figures are the ones of `/results/{id}` and of `fbf compare`
- [x] Each difference between the runs has its warning
- [x] No request reads every simulation of a run
- [x] The loading, error, and empty states work, and the page can be used with the keyboard and on a small screen
- [x] `CAPABILITY_MATRIX.md` and `VISUALIZATION_CATALOG.md` are updated

## Resolution

`/compare` has the table, the success curve, the start months that differ, and the trajectories (D015). The figures of two real
runs of 69,560 simulations are those of `fbf compare`. The page also warns when the studies differ in a setting that is not a
parameter, such as `expense_ratio`.
