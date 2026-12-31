# 018 - Check the Boundary with Core

- **Status:** done
- **Version:** unassigned
- **Priority:** low
- **Created:** 2026-12-31
- **Related:** `AGENTS.md`, Absolute Rules 2 and 6

## Motivation

The contract test refuses only three prefixes of Core, one of which no longer exists. Its list of allowed modules is never
used. So `study_service.py`, `optimization_service.py`, and `test_study_round_trip.py` import modules that are not public
(`fbf.core.domain.model.money`), against rule 2. Rule 6 forbids fixed paths of one machine in the
code, such as `/home/` or `/tmp/`. The test looks for the others but not for `/tmp/`; no file has it today.

## Proposal

Compare each import with the exact list of public modules, as `fbf-api` does, and import `Money` and `Currency` from
`fbf.core.domain`. Add `/tmp/` to the list of texts that the test refuses in the
code, as `fbf-cli` does. Nothing is written to that folder or deleted from it.

## Acceptance criteria

- [x] The test fails with an import of a module that is not public
- [x] No file imports one

## Resolution

The test has the exact names of the public modules, and also finds a submodule imported by name.
