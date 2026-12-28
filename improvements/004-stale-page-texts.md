# 004 - Pages Announce Finished Features as Future

- **Status:** proposed
- **Version:** unassigned
- **Priority:** medium
- **Created:** 2026-12-28
- **Related:** none

## Motivation

Some pages still show development placeholders:

- `/study` says that form editing "will be available in Phase P5", but `/study/edit`
  exists. Its forms open the raw JSON of the API instead of showing the parsed study.
- `/results` says that charts "will be available in future implementation phases", but
  they exist at `/results/{result_id}` and `/optimize`.
- `/` shows "Scaffolding Placeholder — Phase P2 Shell".

`test_study_route` checks the text "Phase P5".

## Proposal

Replace the placeholders with links to the working pages. Decide whether `/study` and
`/results` should be merged into `/study/edit` and `/persistence`.

## Risks

No additional risks identified.

## Tests

Check that the pages link to the working features. Remove the check for "Phase P5".

## Acceptance criteria

- [ ] No page announces a finished feature as future.
- [ ] Only `/compare` keeps a placeholder until P13.
