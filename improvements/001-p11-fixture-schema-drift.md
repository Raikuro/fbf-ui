# 001 - Update P11 Fixtures to the Current Core Schema

- **Status:** done
- **Version:** 0.1
- **Priority:** not set
- **Created:** 2026-12-27 (migrated from `TODO.md`)
- **Related:** none

## Motivation

The full suite fails on `main`. On 2026-12-27, 4 of 20 test files failed, all
P11 persistence and browser tests. Every logged database error was
`NOT NULL constraint failed: planned_units.dataset_start_date`: Core's schema
requires the value, but older test seeders do not supply it.

A full run in the primary checkout gave 245 passed, 2 failed, and 44 errors.

## Resolution

The four P11 seeders now set `dataset_start_date` and `horizon_months`, and record
Core's schema version. The missing version was a second cause, hidden by the
first: the browser tests ran but every API call returned 500.

## Acceptance criteria

- [x] `tools/check.sh` passes on `main` against Core `main`, browser tests included.
