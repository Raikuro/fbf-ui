# AGENTS.md — fbf-ui Agent Guide

This is the standalone `fbf-ui` repository.
It contains the web application interface, application orchestration services, API routes, presentation layer, and interactive visualization engine for the FIRE Backtesting Framework.

---

## Repository Identity

| Property | Value |
|----------|-------|
| Package name | `fbf-ui` |
| Root namespace | `fbf.ui` |
| Runtime dependencies | `fbf-core[numba]`, `pyyaml>=6.0`, `fastapi>=0.110.0`, `uvicorn>=0.28.0`, `pydantic>=2.6.0`, `jinja2>=3.1.0` |
| Python requirement | ≥ 3.13 |
| Console entry point | `fbf-ui` |

---

## Absolute Rules

1. **Never import `fbf.cli` or invoke CLI subprocesses.** `fbf-ui` is a parallel peer delivery component to `fbf-cli`. It interacts exclusively with `fbf-core`.
2. **Never import Core Tier 3 internals.** UI production code may only import Core via Tier 1 facade (`fbf.core`) or documented Tier 2 modules (`fbf.core.study`, `fbf.core.execution`, `fbf.core.optimization`, `fbf.core.persistence`, `fbf.core.domain`).
3. **Never duplicate financial or simulation logic.** All financial arithmetic, SWR solving, portfolio calculations, and policy execution belong strictly in `fbf-core`.
4. **Presentation/API code must never execute raw SQL.** Direct SQL execution in presentation or web router code is forbidden. Database interactions MUST pass through `fbf.core.persistence` repository interfaces.
5. **fbf-core Modification Gate:** The agent must **immediately stop and request explicit user authorization** if completing a UI task requires modifying any code, API, dependency, or configuration in `fbf-core`. Never introduce a UI workaround to bypass a missing core capability.
6. **No machine-specific absolute paths** (`/tmp/`, `/home/`, `/Users/`, `C:\`) in `src/` or `tests/`.
7. **Core must not import UI.** Never reference `fbf.ui` inside `fbf-core`.

---

## Quality Gate

Run from the task's worktree before handing over a branch:

```bash
tools/check.sh                      # lint, types, then every test file (-j 2)
tools/check.sh tests/contract       # lint and types with selected tests
tools/run-tests.sh -j 4 tests/unit  # tests only
```

`tools/check.sh` runs `ruff check src tests`, `mypy --strict src`, and
`tools/run-tests.sh`, and stops at the first failure. The test runner writes one
log per file to `build/test-logs/` and retries failures once. Both scripts test
this checkout's `src/`, even though the shared `.venv` has an editable install
of the primary checkout. A bare `pytest` in a worktree would test the primary
checkout instead.

For interface changes, also check in the running application:

* the affected flow, with its loading, error, and empty states;
* the layout at the relevant screen sizes;
* keyboard navigation and existing accessibility patterns.

For API and server changes, test contracts, input validation, errors, and path
permissions. Never expose credentials or private data to the browser or logs.

---

## How Work Is Done

Follow [`docs/WORKFLOW.md`](docs/WORKFLOW.md) for roles, the work cycle,
integration, releases, and communication. CLI model routing is in
[`docs/AGENT_CLIS.md`](docs/AGENT_CLIS.md). Formats are in
[`docs/TEMPLATES.md`](docs/TEMPLATES.md). Read [`HANDOFF.md`](HANDOFF.md) before
starting.

### Worktrees and commits

* One worktree and branch per task: `tools/create-worktree.sh <task>`. `main` is
  only for integration and stays clean.
* Workers make small steps on their own branch. External CLI workers do not
  commit; the coordinator reviews and commits. Only the coordinator merges to
  `main` and pushes, once the owner has approved the task and the gate shows no
  new failures.
* Never amend, rebase, force-push, or otherwise rewrite shared history without
  the owner's explicit authorization. The same applies to tags and releases.
* Never use `git stash`.
* At most two or three agents build or test at once across all FBF
  repositories. Run the full suite alone.
* Consumers test against the primary Core checkout by default. To test against
  a Core worktree, set `FBF_CORE_SRC=../fbf-core_wt_<task>/src`.

### Language

Repository content is in English, including file and folder names, comments, and
commits. Talk to the owner in Spanish. Files are UTF-8.

### Prohibited

* Showing or copying secrets, or committing private data (`private_data/`,
  `.env_agents`).
* Killing processes or deleting files that are not yours.
* Weakening or deleting tests to make them pass.

### If the owner says STOP (or PARA)

Stop. Record the state in `HANDOFF.md` and do nothing else first.

---

## Documentation Authority

| Question | Authority |
|----------|-----------|
| Current code behavior | Code + tests |
| Intended UI architecture | ARCHITECTURE.md |
| Decisions and rejected alternatives | docs/DECISIONS.md |
| CLI to UI capability map | docs/CAPABILITY_MATRIX.md |
| Visualization catalog | docs/VISUALIZATION_CATALOG.md |
| Plan by version and phase | docs/ROADMAP.md |
| Current state and next step | HANDOFF.md |
| Open work: ideas, tasks, and known defects | improvements/ |
| Way of working and templates | docs/WORKFLOW.md, docs/TEMPLATES.md |
| External agent CLI routing and commands | docs/AGENT_CLIS.md |

---

## Past Failures

| What happened | Rule |
|---|---|
| A shared editable install makes a bare `pytest` in a worktree import the primary checkout | Run tests through `tools/run-tests.sh` |
