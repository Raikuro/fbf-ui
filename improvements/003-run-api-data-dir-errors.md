# 003 - Run API Data Directory Errors

- **Status:** proposed
- **Version:** unassigned
- **Priority:** medium
- **Created:** 2026-12-28
- **Related:** none

## Motivation

`/api/v1/run` and other users of `StudyService.resolve_data_dir` return the
server's absolute path in "not found" and "not a directory" errors. A `data_dir`
with a NUL byte or an over-long segment returns 500. The P12 review found this;
P12 fixed it only for `/api/v1/optimize`, in `src/fbf/ui/api/errors.py`.

## Proposal

Reuse the helper from `src/fbf/ui/api/errors.py` in `run.py` and check `study.py`.

## Risks

No additional risks identified.

## Tests

Add coverage for sanitized errors and invalid `data_dir` values on affected routes.

## Acceptance criteria

- [ ] Affected routes do not expose absolute server paths in data directory errors.
- [ ] NUL bytes and over-long path segments return validation errors, not 500.
- [ ] Existing route error contracts remain covered.
