# 020 - One Copy of the Code of the Pages

- **Status:** proposed
- **Version:** unassigned
- **Priority:** low
- **Created:** 2026-12-31
- **Related:** `fbf-core` 054

## Motivation

- `results/detail.html:158-299` has its own copy of the functions of `runs.js` and `compare.js` for errors, dates, money, and charts, and
  they differ: a success rate of 3 in 2,000 is 0.1 % in two pages and 0.2 % in `optimize.html:323-366`.
- `visualization/transformers.py` and `models.py` describe a chart to one page, which ignores most of it and looks for the criterion in
  the text of a label (`optimize.html:1003-1004`).
- Without use: `POST /study/upload`, the only reason for `python-multipart`; the exports of `orchestration/__init__.py`; and the
  message for a missing `uvicorn`, which is required.

## Proposal

Move the functions to a shared file, with one rule for rounding. Draw the chart from the figures of the answer. Delete what has
no use. About 300 lines less.

## Risks

- One rounding rule changes digits that are shown.

## Acceptance criteria

- [ ] Each function of the pages exists once
- [ ] The same rate is shown equal in every page
- [ ] `python-multipart` is not required
