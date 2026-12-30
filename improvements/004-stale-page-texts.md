# 004 - Pages Announce Finished Features as Future

- **Status:** done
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

- [x] No page announces a finished feature as future.
- [x] Only `/compare` keeps a placeholder until P13.

## Resolution

`/study` redirects to `/study/edit`, which now loads a study from a file, a path of the server, or pasted YAML.
`/results` redirects to `/runs`. The start page links to the pages that work.
