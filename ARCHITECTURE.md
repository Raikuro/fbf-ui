# FBF UI Architecture — FIRE Backtesting Framework Web Interface

This document describes the high-level architecture of `fbf-ui`: the web interface, application orchestration layer, visualization pipeline, and API boundaries.

For architectural decision rationale, see [docs/DECISIONS.md](./docs/DECISIONS.md).

---

## 1. System Position & Boundaries

`fbf-ui` is a client of the service `fbf-api`, and a peer of `fbf-cli`:

```text
 fbf-ui ──┐
          ├── HTTP ──► fbf-api ──► PostgreSQL
 fbf-cli ─┘               │
                          ▼
                       fbf-core
```

The service validates, runs, and stores the studies. `fbf-ui` uses `fbf-core` only to read, edit, and write the
definition of a study ([ADR 002](docs/DECISIONS.md)).

### Absolute Boundary Rules
1. **`fbf-ui` never imports `fbf-cli` or `fbf-api`, or runs their commands.**
2. **`fbf-ui` never duplicates financial, simulation, allocation, or SWR optimization logic.**
3. **`fbf-core` never imports `fbf-ui`.**
4. **`fbf-ui` runs no study, opens no database, and keeps no run or result in memory.**

---

## 2. Layer Architecture

`fbf-ui` is organized into distinct architectural layers:

```text
Presentation     server-rendered pages; their JavaScript calls the API layer
     │ HTTP / DTOs
API layer        FastAPI routers
     │
Orchestration    StudyService, run_service, optimization_service, compare_service,
     │           export_service
     │                                   │
ApiClient ──HTTP──► fbf-api        Visualization (chart specifications)
```

### 2.1 API Seam & Frontend Independence (ADR 001)
* FastAPI provides a strongly typed REST / HTTP API boundary.
* The API exposes decoupled DTOs (`Pydantic` schemas) rather than raw `fbf-core` domain objects.
* Pages are Jinja2 HTML templates that call the API and draw with Chart.js, loaded from a CDN.
* Another frontend can replace the pages without changing the application or domain contracts.

### 2.2 Application Orchestration
* `ApiClient`: the routes of `fbf-api` that the UI uses. A refusal of the service reaches the browser with its status, code, and message. A service that does not answer is a 503 that says how to start it.
* `StudyService`: parses YAML, maps it to the form and back, and writes the definition that the service receives. Validation and preview ask the service for an estimate.
* `run_service`: sends, lists, cancels, pauses, and resumes runs, and builds the statistics, the cohort grid, and the trajectories of one configuration ([D012](docs/DECISIONS.md)).
* `optimization_service`: sends a rate search as a study, and reads its curve and highest rates ([D011](docs/DECISIONS.md)).
* `compare_service`: compares chosen configurations of one run or of several ([D015](docs/DECISIONS.md)).
* `export_service`: streams the package of a run, and `study_yaml` writes its definition as YAML ([D016](docs/DECISIONS.md)).

### 2.3 Visualization Architecture
`fbf.ui.visualization` builds specifications for charts with derived data, such as bins, units, or marks. Charts that only draw DTO figures, such as those of `/results/{run_id}` and `/compare`, are built in their page ([ADR 005](docs/DECISIONS.md)).

---

## 3. Files and Paths

How a study reaches the UI, and the limit of the paths of the server, are in [ADR 003](docs/DECISIONS.md). The datasets belong to the service ([ADR 006](docs/DECISIONS.md)).

---

## 4. Reproducibility Envelope

Every chart specification carries a `ReproducibilityEnvelopeDTO`: the UI version and, when it comes from a run, the Core version that ran it, `definition_hash`, `data_hash`, and the time it finished. The page of the run shows the `definition_hash` and `data_hash`. An exported package or chart has them too ([D016](docs/DECISIONS.md)).

---

## 5. Architectural Contract Discipline

`tests/contract/test_ui_boundaries.py` checks that:
- `fbf.ui` does not import `fbf.cli`;
- `fbf.ui` imports Core only through Tier 1 and Tier 2;
- `fbf.ui` does not import SQLite, threads, or the execution, optimization, and persistence modules of Core;
- no source or test file contains a machine-specific absolute path;
- `fbf-core` does not import `fbf.ui`.

Reviewers check the other boundary rules in section 1, such as not duplicating financial logic.
