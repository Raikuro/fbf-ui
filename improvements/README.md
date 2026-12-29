# Improvements

One card per idea, task, or known defect. This is the only register of open
work. Copy the card format from `TEMPLATES.md` in the `superagente-web` repository.

Statuses: `proposed`, `approved`, `in progress`, `done`, `discarded`. Anyone may
propose a card; the owner approves it. A discarded card links to the decision
that explains why.

Delete a card once it is `done` or `discarded`; Git keeps its text. Numbers are not
reused. The next number is 009.

| No. | Improvement | Status | Priority | Version |
|---|---|---|---|---|
| 003 | [Run API data directory errors](003-run-api-data-dir-errors.md) | approved | medium | unassigned |
| 004 | [Pages announce finished features as future](004-stale-page-texts.md) | approved | medium | unassigned |
| 005 | [Chart transformers that no page uses](005-unused-chart-transformers.md) | approved | low | unassigned |
| 006 | [Add a Board of Runs](006-run-board.md) | approved | high | unassigned |
| 007 | [Use fbf-api to Run Studies](007-api-client.md) | approved | high | unassigned |
| 008 | [The study form drops settings](008-form-drops-study-settings.md) | proposed | high | unassigned |

Pending phases P13 to P15 are described in
[`docs/ROADMAP.md`](../docs/ROADMAP.md). Create a card for a phase when work on it
is approved.
