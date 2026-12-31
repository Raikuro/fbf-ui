# 018 - Check the Boundary with Core

- **Status:** proposed
- **Version:** unassigned
- **Priority:** low
- **Created:** 2026-12-31
- **Related:** `AGENTS.md`, Absolute Rules 2 and 6

## Motivation

The contract test refuses only three prefixes of Core, one of which no longer exists. Its list of allowed modules is never
used. So `study_service.py`, `optimization_service.py`, and `test_study_round_trip.py` import modules that are not public
(`fbf.core.domain.model.money`), against rule 2. Nor does any test look for the `/tmp/` of rule 6.

## Proposal

Compare each import with the exact list of public modules, as `fbf-api` does, and import `Money` and `Currency` from
`fbf.core.domain`. Add `/tmp/` to the paths that the test refuses.

## Acceptance criteria

- [ ] The test fails with an import of a module that is not public
- [ ] No file imports one
