# Architectural Decision Records (ADRs) — fbf-ui

This document records the architectural decision history for `fbf-ui`.

---

## Decision Index

Cite decisions by number. `ADR 001` to `ADR 006` are `D001` to `D006`. New decisions are appended with the heading
`## Dnnn. <Title>` and a row here. Earlier headings keep their original text so
existing links still work.

| No. | Decision |
|---|---|
| D001 | [ADR 001: Web Framework & Presentation Architecture](#adr-001-web-framework--presentation-architecture) |
| D002 | [ADR 002: Ecosystem Dependency Strategy & Independence](#adr-002-ecosystem-dependency-strategy--independence) |
| D003 | [ADR 003: Explicit File & Storage Semantics & Path Security](#adr-003-explicit-file--storage-semantics--path-security) |
| D004 | [ADR 004: Canonical Configuration Model & UI DTO Boundary](#adr-004-canonical-configuration-model--ui-dto-boundary) |
| D005 | [ADR 005: Visualization Pipeline Architecture](#adr-005-visualization-pipeline-architecture) |
| D006 | [ADR 006: Dataset Directory Contract](#adr-006-dataset-directory-contract) |
| D007 | [D007. Adopt the Shared Agent Workflow](#d007-adopt-the-shared-agent-workflow) |
| D008 | [D008. Delegate Implementation to Free-Tier Agent CLIs](#d008-delegate-implementation-to-free-tier-agent-clis) |
| D009 | [D009. Run CI Only for Releases and Use Development Versions](#d009-run-ci-only-for-releases-and-use-development-versions) |
| D010 | [D010. Reference the General Instructions from a Separate Repository](#d010-reference-the-general-instructions-from-a-separate-repository) |
| D011 | [D011. Judge SWR and Capital Preservation with Core's Verdicts](#d011-judge-swr-and-capital-preservation-with-cores-verdicts) |

---

## ADR 001: Web Framework & Presentation Architecture

### Context
`fbf-ui` requires a high-performance, strongly typed web application delivery layer to expose `fbf-core` capabilities and render interactive financial charts.

### Decision
We select **FastAPI** + **Uvicorn** + **Pydantic v2** as the application backend framework, combined with server-rendered Jinja2 templates and client-side Chart specs (Chart.js / Plotly.js).

### Rationale
1. Native Python 3.13 support with 100% strict typing.
2. Fast async execution state polling for long-running backtests.
3. Explicit REST API seam (Pydantic DTOs) keeping frontend decoupled. If interactive complexity requires a full React/Svelte SPA in future phases, the API layer remains untouched.

### Rejected Alternatives
* *Streamlit / Gradio*: Rejected due to state mutation unpredictability, session isolation issues, and lack of explicit layer separation.
* *Heavy Node SPA (React/Vue) in Phase 1*: Deferred for initial bootstrap to keep single-command installation (`pip install -e .`) and agent productivity simple.

---

## ADR 002: Ecosystem Dependency Strategy & Independence

### Context
`fbf-ui` is part of the FBF ecosystem, which includes `fbf-core` (simulation engine) and `fbf-cli` (command line interface).

### Decision
`fbf-ui` depends directly on `fbf-core[numba]>=0.5.0,<0.7.0` (Tier 1 facade & Tier 2 modules). `fbf-ui` maintains zero dependency on `fbf-cli` and never invokes CLI subprocesses. `fbf-cli` and `fbf-ui` are parallel peer delivery mechanisms over `fbf-core`.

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
5. **SQLite Database Reference**: Path to local `.db`/`.sqlite` file managed via `fbf.core.persistence`.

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
Client Renderer (Chart.js/Plotly.js)
```

Financial calculations MUST NOT be implemented inside JS chart code or presentation view templates.


---

## ADR 006: Dataset Directory Contract

### Context
`fbf-core` 0.2 removed dataset identity (`Dataset.version` / `Dataset.identifier`) and resolves canonical data exclusively from a filesystem directory. Historical SQLite records may still contain a legacy `dataset_identifier`, but it no longer identifies resolvable data.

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

**Context:** The FBF repositories had different, partly conflicting rules for
commits, open work, and project state. The owner chose one way of working for
all of them.

**Decision:** Follow `docs/WORKFLOW.md`. Work happens in one
worktree and branch per task, with small commits, and the coordinator integrates.
Decisions are numbered, open work lives in `improvements/`, and the current state
lives in `HANDOFF.md`. Agent roles and models are defined in `.claude/agents/`.

This replaces:

- one commit per phase, with authorization for each commit;
- `TODO.md` as the register of open work;
- `CURRENT_STATE.md`, replaced by `HANDOFF.md`.

**Alternatives rejected:** Linking to one copy outside the repositories. Each
repository is cloned on its own, so its rules must travel with it.

**Consequences and limits:** `docs/WORKFLOW.md` and `docs/TEMPLATES.md` are
identical in the three repositories and must change together. Rewriting history,
tagging, and publishing still need the owner's explicit authorization.

**Tests:** None. This decision changes process, not product behaviour.

---

## D008. Delegate Implementation to Free-Tier Agent CLIs

**Context:** The owner chose Claude Code to coordinate work and external agent
CLIs to implement assignments, using their free tiers.

**Decision:** Claude Code is the coordinator. External agent CLIs implement
assignments using the routing and free-tier rules in
`docs/AGENT_CLIS.md`. The coordinator reviews their diffs,
runs the gate, and commits. For external CLIs, this supersedes D007's
worker-commit rule and agent-model rules. `docs/AGENT_CLIS.md` is a third shared
file alongside `docs/WORKFLOW.md` and `docs/TEMPLATES.md`.

**Alternatives rejected:** Claude subagents as default implementers, because
the owner wants external CLIs to implement (they remain the last resort);
Gemini CLI, retired for individual accounts; paid tiers.

**Consequences and limits:** Never buy credits, enable paid overage, add a
payment method, or switch to a paid API key. When a quota runs out, use the
next CLI in the routing table. Only when every external quota is used up may the
coordinator run Claude subagents, following the repository rules.
Routing is provisional and must be updated with evidence from real assignments.
Availability is tracked in the owner-editable register because some CLIs give
no reset time. Gemini CLI was rejected; the Gemini API free tier is wanted
instead and awaits the owner's key.

**Tests:** None. This decision changes process, not product behaviour.

---

## D009. Run CI Only for Releases and Use Development Versions

**Context:** Every push started a GitHub Actions run that repeated the local gate,
and following those runs cost agent tokens. The packages also declared version
`0.1.0`, as if it were already released.

**Decision:** Tests run locally during development and on GitHub only for releases.
This repository has no CI workflow yet; one added later follows the same rule.
All three packages stay at `0.1.0.dev0` until the owner releases 0.1.0.

**Alternatives rejected:** The literal `0.1.0-SNAPSHOT`, because it is not a valid
Python version and the package would not build.

**Consequences and limits:** Between releases nothing checks Python 3.13 or a clean
environment automatically, so a problem there appears only at release time. Start
the workflow by hand after a risky dependency or packaging change.

**Tests:** The package builds and reports `0.1.0.dev0`.

---

## D010. Reference the General Instructions from a Separate Repository

**Context:** The three FBF repositories each kept an identical copy of the general
instructions. Every change had to be made three times, and other projects or
computers could not reuse them.

**Decision:** `WORKFLOW.md`, `TEMPLATES.md`, and `AGENT_CLIS.md` live only in the
private repository `Raikuro/superagente-web`, cloned next to this one.
[`AGENTS.md`](../AGENTS.md) references it and keeps the rules specific to this
repository. This supersedes the shared-copy rule in D007 and D008; the rest of
both decisions stands. References to `docs/WORKFLOW.md`, `docs/TEMPLATES.md`, and
`docs/AGENT_CLIS.md` in earlier decisions now mean the files there.

**Alternatives rejected:** A Git submodule, because it adds a pinned commit to
update in every repository and breaks public clones. Moving `.claude/agents/` and
`tools/` too, because Claude Code reads agents from the project and the quality
gate must work in a public clone.

**Consequences and limits:** Reading a file costs the same tokens wherever it is,
and work across repositories now reads one copy instead of three. Public
contributors cannot see the general instructions, so `AGENTS.md` must be enough on
its own. The reference is not pinned: a change there applies to every project at
once.

**Tests:** None. This decision changes process, not product behaviour.

---

## D011. Judge SWR and Capital Preservation with Core's Verdicts

**Context:** P12 needs success rates per withdrawal rate and a maximum safe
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
