# CLI to UI Capability Map — fbf-ui

Where each `fbf-cli` capability is available in the UI. Pending phases are described in the
[roadmap](ROADMAP.md). API routes start with `/api/v1`.

| CLI command | UI page | API routes | Status |
|---|---|---|---|
| `fbf validate` | `/study/edit` | `/study/validate-form` | available |
| `fbf run --dry-run` | `/study/edit` | `/study/preview` | available |
| `fbf run` | `/study/edit` starts the job, `/run` follows it | `/run/execute`, `/run/execute-config`, `/run/status/{job_id}`, `/run/cancel/{job_id}` | available |
| `fbf optimize` | `/optimize` | `/optimize`, `/optimize/{job_id}` with `/result`, `/distribution`, and `/cancel` | available |
| `fbf list` | `/persistence`, `/persistence/experiments/{id}` | `/persistence/experiments`, `/persistence/plans/{id}/results` | available |
| `fbf compare` | `/compare` (placeholder) | none | P13 |
| `fbf export` | none | none | P14 |
| `fbf config` | none | none | not planned: the CLI configuration file does not apply to the UI |

The UI also offers what the CLI does not:

- loading a study from an upload, a server path, or pasted YAML at `/study`
  (`/study/upload`, `/study/parse-path`, `/study/parse-text`), and a form editor at
  `/study/edit`, which exports the edited study as YAML (`/study/export`);
- charts of a stored result at `/results/{result_id}` (`/persistence/results/{id}` with
  `/summary`, `/statistics`, `/trajectory`, `/parameters`, and `/cohort-grid`).

## Execution and Storage

| Workflow | Execution | Storage |
|---|---|---|
| Study run | background job, `iter_execute_study_plan` | SQLite file `retirement_simulation.db` in the directory where the server starts |
| SWR optimization | background job, `optimize_study_swr` | memory only (D011) |
