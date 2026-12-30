# CLI to UI Capability Map — fbf-ui

Where each `fbf-cli` capability is available in the UI. Pending phases are described in the
[roadmap](ROADMAP.md). API routes start with `/api/v1`.

| CLI command | UI page | API routes | Status |
|---|---|---|---|
| `fbf validate` | `/study/edit` | `/study/validate-form` | available |
| `fbf run` | `/study/edit` sends it, `/runs/{id}` follows it | `POST /runs`, `/runs/{id}` | available |
| `fbf status` | `/runs`, `/runs/{id}` | `/runs/{id}` | available |
| `fbf cancel` | `/runs`, `/runs/{id}` | `/runs/{id}/cancel` | available |
| `fbf pause` | `/runs`, `/runs/{id}` | `/runs/{id}/pause` | available |
| `fbf resume` | `/runs`, `/runs/{id}` | `/runs/{id}/resume` | available |
| `fbf optimize`, `fbf highest-rates` | `/optimize` | `/optimize`, `/optimize/{id}/result`, `/optimize/{id}/distribution` | available, for one portfolio and one horizon |
| `fbf list` | `/runs` | `/runs` | available |
| `fbf results` | `/results/{id}`, one configuration at a time | `/runs/{id}/results` | available |
| `fbf compare` | `/compare`, from two to six configurations of one run or of several, without a ranking | `/compare` | available |
| `fbf export` | `/runs/{id}` and `/results/{id}`, the summary and the outcomes in one ZIP; the months only of the trajectories shown, from their chart | `/runs/{id}/package` | available, in CSV |
| `fbf config` | none | none | not planned: each client has its own settings file |

The UI also offers what the CLI does not:

- a form editor at `/study/edit`, which loads a study from a file or pasted YAML (`/study/parse-text`) or a server
  path (`/study/parse-path`), shows a preview (`/study/preview`), and exports the edited study as YAML
  (`/study/export`);
- charts of one configuration of a run at `/results/{id}` (`/runs/{id}/configurations/{index}` with
  `/statistics`, `/cohort-grid`, and `/trajectories/{cohort}`);
- the success curve of a run and the start months that differ between configurations, at `/compare` (`/compare/curve`,
  `/compare/start-months`);
- the study and the identification of a run next to its results, and each chart as an image or as its figures
  ([D016](DECISIONS.md#d016-export-a-run-with-what-repeats-it)).

Everything is run and stored by `fbf-api` ([ADR 002](DECISIONS.md#adr-002-ecosystem-dependency-strategy--independence)).
