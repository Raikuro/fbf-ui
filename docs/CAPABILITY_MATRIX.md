# CLI to UI Capability Map — fbf-ui

Where each `fbf-cli` capability is available in the UI. API routes start with `/api/v1`.

| CLI command | UI page | API routes | Status |
|---|---|---|---|
| `fbf validate` | `/study/edit` | `/study/validate-form` | available |
| `fbf run` | `/study/edit` sends it, `/runs/{id}` follows it | `POST /runs`, `/runs/{id}` | available |
| `fbf status` | `/runs`, `/runs/{id}` | `/runs/{id}` | available |
| `fbf cancel` | `/runs`, `/runs/{id}` | `/runs/{id}/cancel` | available |
| `fbf delete` | `/runs`, `/runs/{id}` | `DELETE /runs/{id}` | available |
| `fbf pause` | `/runs`, `/runs/{id}` | `/runs/{id}/pause` | available |
| `fbf resume` | `/runs`, `/runs/{id}` | `/runs/{id}/resume` | available |
| `fbf optimize`, `fbf highest-rates` | `/optimize` | `/optimize`, `/optimize/{id}/result`, `/optimize/{id}/distribution` | available, for one portfolio and one horizon, without conditions on the market at the start |
| `fbf list` | `/runs` | `/runs` | available |
| `fbf results` | `/results/{id}`, one configuration at a time | `/runs/{id}/results` | available |
| `fbf compare` | `/compare`, from two to six configurations of one run or of several, without a ranking or conditions on the market at the start | `/compare` | available |
| `fbf export` | `/runs/{id}` and `/results/{id}`, the summary and the outcomes in one ZIP; the months only of the trajectories shown, from their chart | `/runs/{id}/package` | available, in CSV |
| `fbf config` | none | none | not planned: each client has its own settings file |

The UI also offers what the CLI does not:

- a form editor at `/study/edit`, which loads a study from a file or pasted YAML (`/study/parse-text`) or a server
  path (`/study/parse-path`; see [ADR 003](DECISIONS.md#adr-003-explicit-file-semantics--path-security)), shows a
  preview (`/study/preview`), and exports the edited study as YAML (`/study/export`);
- charts of one configuration of a run at `/results/{id}` (`/runs/{id}/configurations/{index}` with
  `/statistics`, `/cohort-grid`, and `/trajectories/{cohort}`);
- the success curve of a run and the start months that differ between configurations, at `/compare` (`/compare/curve`,
  `/compare/start-months`);
- the study and the identification of a run in one package with its results, and each chart as an image or as its figures
  ([D016](DECISIONS.md#d016-export-a-run-with-what-repeats-it)).
