# 005 - Chart Transformers That No Page Uses

- **Status:** approved
- **Version:** unassigned
- **Priority:** low
- **Created:** 2026-12-28
- **Related:** none

## Motivation

The API uses only `build_swr_comparison_chart` and `build_terminal_wealth_histogram` of
`ResultVisualizationTransformer`. The charts at `/results/{result_id}` are built again in
JavaScript in `results/detail.html`, so the wealth distribution, failure timeline,
trajectory, heatmap, summary card, and single-series SWR curve builders run only in tests.
Those tests do not protect what the user sees.

## Proposal

Either serve these chart specifications from the API and simplify the template, as ADR 005
describes, or delete the unused builders and their tests.

## Risks

Moving the charts to the API changes how the result page loads.

## Tests

The browser tests of the result page must still pass.

## Acceptance criteria

- [ ] Each chart has one implementation, used by its page.
