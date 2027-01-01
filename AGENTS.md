# AGENTS.md — fbf-ui Agent Guide

This is the standalone `fbf-ui` repository.
It contains the web pages of the FIRE Backtesting Framework, their API routes, and their charts. It is a client of the service `fbf-api`, which reads, runs, and stores the studies.

---

## Repository Identity

| Property | Value |
|----------|-------|
| Package name | `fbf-ui` |
| Root namespace | `fbf.ui` |
| Runtime dependencies | `pyyaml>=6.0`, `fastapi>=0.110.0`, `uvicorn>=0.28.0`, `pydantic>=2.6.0`, `jinja2>=3.1.0` |
| Python requirement | ≥ 3.13 |
| Console entry point | `fbf-ui` |

---

## Absolute Rules

1. **Never import `fbf.cli` or invoke CLI subprocesses.** `fbf-ui` is a parallel peer delivery component to `fbf-cli`. Never import `fbf.api` either: talk to the service over HTTP.
2. **Never import Core** (`fbf.core`), in the code or in the tests. The service reads, checks, and runs the studies, and gives the version of Core.
3. **Never duplicate financial or simulation logic.** All financial arithmetic, SWR solving, portfolio calculations, and policy execution belong strictly in `fbf-core`, and `fbf-api` gives their results.
4. **Never run a study, open a database, or keep runs or results in the server.** They belong to `fbf-api` (ADR 002).
5. **Modification Gate:** The agent must **immediately stop and request explicit user authorization** if completing a UI task requires modifying any code, API, dependency, or configuration in `fbf-core` or `fbf-api`. Never introduce a UI workaround to bypass a capability that they lack.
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

`tools/check.sh` runs `ruff check .`, `mypy --strict .`, and
`tools/run-tests.sh`, and stops at the first failure. The test runner writes one
log per file to `build/test-logs/` and retries failures once. Both scripts test
this checkout's `src/`, even though the shared `.venv` has an editable install
of the primary checkout. A bare `pytest` in a worktree would test the primary
checkout instead.

`tests/integration/test_real_service.py` and `tests/integration/test_real_browser.py` start `fbf-api` and an empty
PostgreSQL in Docker through `tests/real_service.py`, from the installed checkout `../fbf-api` or the one in
`FBF_API_DIR`, and are skipped without an installed checkout of `fbf-api` and the data of `fbf-core`, next to
this repository. The browser file also runs Chromium
against the UI under uvicorn. The other tests that need a service use the fake one of `tests/support.py`.

For interface changes, also check in the running application:

* the affected flow, with its loading, error, and empty states;
* the layout at the relevant screen sizes;
* keyboard navigation and existing accessibility patterns.

For API and server changes, test contracts, input validation, errors, and path
permissions. Never expose credentials or private data to the browser or logs.

---

## How Work Is Done

The general way of working is in the private repository
[`Raikuro/superagente-web`](https://github.com/Raikuro/superagente-web), which
`~/.superagente` links to:

* `~/.superagente/docs/WORKFLOW.md`: roles, work cycle, integration, releases
* `~/.superagente/docs/AGENT_CLIS.md`: subagents and external agent CLIs
* `~/.superagente/docs/TEMPLATES.md`: formats

If it is missing, follow "Set Up a Computer" in that repository's `README.md`.
Without access, the rules in this file are enough to contribute. Read only the
document the task needs. This file wins where they differ. Read
[`HANDOFF.md`](HANDOFF.md) before starting.

### Worktrees and commits

* One worktree and branch per task: `tools/create-worktree.sh <task>`. `main` is
  only for integration and stays clean.
* A change is merged to `main` only once the owner has approved the task and the
  gate shows no new failures.
* Never amend, rebase, force-push, or otherwise rewrite shared history without
  the owner's explicit authorization. The same applies to tags and releases.
* Never use `git stash`.
* When a change spans repositories, integrate `fbf-core` first, then test each
  consumer against it.
* The version is in `pyproject.toml` and in the package's `__version__`; change
  both together.
* The integration tests run the service with the primary Core checkout by default. To test it
  with a Core worktree, set `FBF_CORE_SRC=../fbf-core_wt_<task>/src`.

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

## Documentation

| Question | Authority |
|----------|-----------|
| Current code behavior | Code + tests |
| Intended UI architecture | `ARCHITECTURE.md` |
| Decisions and rejected alternatives | `docs/DECISIONS.md` |
| CLI to UI capability map | `docs/CAPABILITY_MATRIX.md` |
| Visualization catalog | `docs/VISUALIZATION_CATALOG.md` |
| Plan by version and phase | `docs/ROADMAP.md` |
| Current state and next step | `HANDOFF.md` |
| Open work: ideas, tasks, and known defects | `improvements/` |
| Installation and use | `README.md` |
| Way of working and templates | `superagente-web` repository (private) |

Documentation describes only the current state. Git keeps the past. These rules
stop documents from growing without limit, and they win over the general guides:

* **Rewrite, do not append.** When something changes, edit the text that described
  it. Do not leave "formerly", "superseded", "retired", or "corrected" notes.
* **`docs/DECISIONS.md` holds only decisions in force.** Rewrite a changed decision
  in place, under the same number, and delete one that no longer applies.
* **`docs/ROADMAP.md` holds only pending phases.** Delete a phase when it is complete.
* **`HANDOFF.md` holds one current state**, not a list of dated entries.
* **`improvements/` holds only open cards.** Delete a finished or discarded card.
* **One home per fact**, given by the table above. Everywhere else, link to it.
* **Do not add** design or implementation reports, audits, progress snapshots,
  benchmarks, or session notes. Move the decisions that last to
  `docs/DECISIONS.md` and delete the rest when the work ends.
* **Tests must not check the wording of documents.**

A prohibition still in force, an accepted limitation, or a rejected alternative is
current information: keep it, in one sentence if possible.

---

## Past Failures

| What happened | Rule |
|---|---|
| A shared editable install makes a bare `pytest` in a worktree import the primary checkout | Run tests through `tools/run-tests.sh` |
