# Architectural Decisions — fbf-ui

The decisions, accepted limitations, and rejected alternatives in force today.

This document does not grow with history. When a decision changes, rewrite its record
in place. When it no longer applies, delete it. Git keeps the old text.

---

## Decision Index

Cite decisions by number. `ADR 001` to `ADR 006` are `D001` to `D006`. A new decision
takes the next number, D013, with the heading `## Dnnn. <Title>` and a row here. Numbers
of deleted decisions are not reused.

| No. | Decision |
|---|---|
| D001 | [ADR 001: Web Framework & Presentation Architecture](#adr-001-web-framework--presentation-architecture) |
| D002 | [ADR 002: Ecosystem Dependency Strategy & Independence](#adr-002-ecosystem-dependency-strategy--independence) |
| D003 | [ADR 003: Explicit File & Storage Semantics & Path Security](#adr-003-explicit-file--storage-semantics--path-security) |
| D004 | [ADR 004: Canonical Configuration Model & UI DTO Boundary](#adr-004-canonical-configuration-model--ui-dto-boundary) |
| D005 | [ADR 005: Visualization Pipeline Architecture](#adr-005-visualization-pipeline-architecture) |
| D006 | [ADR 006: Dataset Directory Contract](#adr-006-dataset-directory-contract) |
| D007 | [D007. Adopt the Shared Agent Workflow](#d007-adopt-the-shared-agent-workflow) |
| D009 | [D009. Run CI Only for Releases and Use Development Versions](#d009-run-ci-only-for-releases-and-use-development-versions) |
| D011 | [D011. Judge SWR and Capital Preservation with Core's Verdicts](#d011-judge-swr-and-capital-preservation-with-cores-verdicts) |
| D012 | [D012. Show One Parameter Set at a Time in the Cohort Heatmap](#d012-show-one-parameter-set-at-a-time-in-the-cohort-heatmap) |

---

## ADR 001: Web Framework & Presentation Architecture

### Context
`fbf-ui` requires a high-performance, strongly typed web application delivery layer to expose `fbf-core` capabilities and render interactive financial charts.

### Decision
We select **FastAPI** + **Uvicorn** + **Pydantic v2** as the application backend framework, combined with server-rendered Jinja2 templates and client-side Chart.js charts.

### Rationale
1. Native Python 3.13 support with 100% strict typing.
2. Fast async execution state polling for long-running backtests.
3. Explicit REST API seam (Pydantic DTOs) keeping frontend decoupled. A React or Svelte SPA could replace the pages without changing the API.

### Rejected Alternatives
* *Streamlit / Gradio*: Rejected due to state mutation unpredictability, session isolation issues, and lack of explicit layer separation.
* *Node SPA (React/Vue)*: Rejected to keep installation to one command (`pip install -e .`).

---

## ADR 002: Ecosystem Dependency Strategy & Independence

### Context
`fbf-ui` is part of the FBF ecosystem, which includes `fbf-core` (simulation engine) and `fbf-cli` (command line interface).

### Decision
`fbf-ui` depends directly on `fbf-core[numba]` (Tier 1 facade & Tier 2 modules), without a version pin because the FBF packages are versioned and released together. `fbf-ui` maintains zero dependency on `fbf-cli` and never invokes CLI subprocesses. `fbf-cli` and `fbf-ui` are parallel peer delivery mechanisms over `fbf-core`.

### Rationale
Clean architecture requires clear dependency direction. Web UI and CLI are presentation/delivery mechanisms. Neither should depend on the other.

---

## ADR 003: Explicit File & Storage Semantics & Path Security

### Context
Users need to load YAML study configurations and open SQLite study databases, operating across local desktop and web environments.

### Decision
`fbf-ui` explicitly categorizes 5 storage modes:
1. **Uploaded Configuration**: EPHEMERAL upload via HTTP multipart form (`POST /api/v1/study/upload`).
2. **Server Filesystem Reference**: Direct server path access (`POST /api/v1/study/parse-path`) constrained by a workspace security boundary. Server path references MUST resolve within a designated workspace root directory (`StudyService.workspace_root`). Arbitrary machine paths and path traversal attempts (`../`) escaping the workspace root are rejected with HTTP 403 Forbidden. Operational dataset directories (`data_dir`) are server filesystem references and use the same workspace root. They must exist and be directories; missing/empty, non-existent, non-directory, and out-of-root values are rejected.
3. **Browser Local FS Reference**: HTML5 File API access.
4. **Persisted Configuration**: Inline configuration stored within SQLite experiment records.
5. **SQLite Database**: A local file managed via `fbf.core.persistence`.

Arbitrary local path assumptions are forbidden in web-only browser modes.

---

## ADR 004: Canonical Configuration Model & UI DTO Boundary

### Context
`fbf-core` defines `StudyConfiguration` as the canonical domain representation for backtest parameters.

### Decision
`fbf-core`'s `StudyConfiguration` remains the single canonical source of truth for backtest configuration. `fbf-ui` exposes Pydantic DTOs (`StudyConfigDTO`) at the API layer, adapting to/from `StudyConfiguration` via `StudyService`.

### Rationale
Prevents duplicate financial configuration models while preventing presentation/API contracts from coupling directly to internal dataclasses.

---

## ADR 005: Visualization Pipeline Architecture

### Context
Financial visualizations (cohort heatmaps, SWR curves, glidepath comparisons) require data transformation before rendering.

### Decision
All financial calculations belong to `fbf-core`. `fbf-ui` provides a dedicated `visualization` transformation layer (`fbf.ui.visualization`) mapping `ResearchExecutionResult` or SQLite DB records to chart view models and JS chart specifications.

```text
fbf-core result / DB
        │
        ▼
UI Result Adapter
        │
        ▼
Visualization View Models
        │
        ▼
Chart Specification (JSON)
        │
        ▼
Client Renderer (Chart.js)
```

Financial calculations MUST NOT be implemented inside JS chart code or presentation view templates.

---

## ADR 006: Dataset Directory Contract

### Context
`fbf-core` resolves datasets only from a filesystem directory and has no dataset identity. Stored SQLite records may contain a legacy `dataset_identifier`, which does not identify resolvable data.

### Decision
1. `data_dir` is the only operational dataset input. It flows through validation, preview, plan construction, execution, and persistence for each job.
2. `dataset_identifier` is nullable legacy display metadata. Existing non-null values remain visible; new records display “Not recorded”.
3. Study YAML describes the study, not its data location. Legacy `dataset:` blocks are accepted but ignored; generated YAML omits them.
4. Dataset directories are constrained to `StudyService.workspace_root`, the existing server-path boundary. No separate dataset-root configuration is introduced.
5. Concurrent execution jobs retain their own `data_dir`; it is passed per job rather than stored as mutable service state.

### Consequences
The deployment must place permitted datasets under the workspace root or configure the service workspace accordingly. Historical records remain browsable without reintroducing identifier-based resolution.

---

## D007. Adopt the Shared Agent Workflow

**Decision:** The general way of working lives only in the private repository
`Raikuro/superagente-web`, cloned next to this one. [`AGENTS.md`](../AGENTS.md)
references it, holds the rules specific to this repository, and wins where they
differ. Claude Code coordinates: it reviews diffs, runs the gate, and commits.
External agent CLIs implement assignments on their free tiers; Claude subagents are
the last resort.

**Why:** One copy serves every project and computer. The owner wants external CLIs to
implement.

**Alternatives rejected:** A copy in each repository, because every change must then be
repeated. A Git submodule, because it needs a pinned commit in every repository and
breaks public clones. Moving `.claude/agents/` and `tools/` out, because Claude Code
reads agents from the project and the gate must work in a public clone. Paid tiers.

**Consequence:** Never buy credits, enable paid overage, add a payment method, or
switch to a paid API key. Public contributors cannot see the general guides, so
`AGENTS.md` must be enough on its own. The reference is not pinned: a change there
applies to every project at once. Rewriting history, tagging, and publishing need the
owner's explicit authorization.

---

## D009. Run CI Only for Releases and Use Development Versions

**Decision:** Tests run locally during development and on GitHub only for releases.
This repository has no CI workflow; one added later follows the same rule. The three
FBF packages stay at `0.1.0.dev0` until the owner releases 0.1.0.

**Why:** Running CI on every push repeats the local gate and costs agent tokens. A
development version does not claim to be released.

**Alternatives rejected:** `0.1.0-SNAPSHOT`, because it is not a valid Python version.

**Consequence:** Nothing checks Python 3.13 or a clean environment automatically. Check
both by hand before a release and after a risky dependency or packaging change.

---

## D011. Judge SWR and Capital Preservation with Core's Verdicts

**Context:** `/optimize` needs success rates per withdrawal rate and a maximum safe
rate. Core's `optimize_study_swr` needs an evaluator supplied by the caller.

**Decision:** The UI evaluator counts only Core's `statistics.success`. Capital
preservation is a second run with `final_value_target` set to 1; Core judges
whether final real wealth is at least initial wealth. Core's solver searches
only between the highest curve rate that reaches the target and the next one, so
the maximum never contradicts the curve. Support `FixedRealWithdrawalPolicy`, one
allocation, one horizon, and at most 31 rates. Evaluations run in one background worker and
are shared between the curve and solver. Results stay in memory, keeping the
last 20 jobs until the server restarts.

**Alternatives rejected:** Comparing final wealth with initial wealth in the UI
duplicates financial logic. `ConstantWithdrawalPolicy` withdraws a share of the
current balance; in the ERN data, 100% equity and 30 years, it never depleted
even at 6%, so its curve would mislead. SQLite storage was rejected because Core
has no schema for curves. Adding preservation to stored results was rejected
because aggregation belongs in Core.

**Consequences and limits:** A default run takes about a minute. Cancellation
waits for the evaluation in progress, about 2 seconds. The maximum rate is
accurate to the requested precision, 0.1 percentage points by default.

**Tests:** `tests/integration/test_p12_ern_swr.py` (ERN figures: at 4%, 2060 of
2099 cohorts not depleted and 1778 preserved),
`tests/unit/test_optimization_service.py`, `tests/unit/test_optimize_api.py`,
`tests/browser/test_p12_playwright.py`.

---

## D012. Show One Parameter Set at a Time in the Cohort Heatmap

**Decision:** The heatmap in `/results/{result_id}` shows one pair of equity allocation
and withdrawal rate. Each cell is one simulation: a start cohort and a horizon.
`/parameters` lists the available pairs, and `/cohort-grid` requires both values. Core
selects the pair in SQL before it reads results. The chart is drawn on a canvas with
`chartjs-chart-matrix`.

**Why:** Success depends strongly on both parameters, so an average over them would
mislead. Selecting in SQL avoids reading every unit of a large grid.

**Alternatives rejected:** A success-rate bar chart, because it loses the horizon. An HTML
table, because thousands of DOM cells are slow. Downsampling, because the exact start
months that fail are the point of the chart. Selecting by `params_hash`, because the hash
includes the horizon.

**Consequences and limits:** The page needs internet access: Chart.js and the matrix plugin
load from a CDN with pinned versions.

**Tests:** `tests/unit/test_p11_persistence_service.py`,
`tests/unit/test_p11_persistence_api.py`.
