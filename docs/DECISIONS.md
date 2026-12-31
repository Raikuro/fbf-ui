# Architectural Decisions — fbf-ui

The decisions, accepted limitations, and rejected alternatives in force today.

This document does not grow with history. When a decision changes, rewrite its record
in place. When it no longer applies, delete it. Git keeps the old text.

---

## Decision Index

Cite decisions by number. `ADR 001` to `ADR 006` are `D001` to `D006`. A new decision
takes the next number, D017, with the heading `## Dnnn. <Title>` and a row here. Numbers
of deleted decisions are not reused.

| No. | Decision |
|---|---|
| D001 | [ADR 001: Web Framework & Presentation Architecture](#adr-001-web-framework--presentation-architecture) |
| D002 | [ADR 002: Ecosystem Dependency Strategy & Independence](#adr-002-ecosystem-dependency-strategy--independence) |
| D003 | [ADR 003: Explicit File Semantics & Path Security](#adr-003-explicit-file-semantics--path-security) |
| D004 | [ADR 004: Canonical Configuration Model & UI DTO Boundary](#adr-004-canonical-configuration-model--ui-dto-boundary) |
| D005 | [ADR 005: Visualization Pipeline Architecture](#adr-005-visualization-pipeline-architecture) |
| D006 | [ADR 006: The Service Owns the Data](#adr-006-the-service-owns-the-data) |
| D009 | [D009. CI Trigger and Development Version](#d009-ci-trigger-and-development-version) |
| D011 | [D011. A Rate Search Is One Study with Both Criteria](#d011-a-rate-search-is-one-study-with-both-criteria) |
| D012 | [D012. Show One Configuration at a Time](#d012-show-one-configuration-at-a-time) |
| D013 | [D013. Only This Computer](#d013-only-this-computer) |
| D014 | [D014. The Board Reads the Whole List Again](#d014-the-board-reads-the-whole-list-again) |
| D015 | [D015. Compare Chosen Configurations](#d015-compare-chosen-configurations) |
| D016 | [D016. Export a Run with What Repeats It](#d016-export-a-run-with-what-repeats-it) |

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

### Decision
`fbf-ui` depends on the service `fbf-api` to validate, run, and store studies, and to read their results. It talks to it only over HTTP, with a client of the standard library (`ApiClient`). It has no local mode: without the service, the pages say how to start it.

From `fbf-core` it uses only what reads, edits, and writes a study: `StudyConfiguration`, `StudyDefinition`, `count_configurations`, and `Money`. It runs nothing, plans nothing, and opens no database.

It never imports `fbf-cli` or runs it. Both are clients of the same service, so each sees the runs of the other.

The server keeps no state: every answer comes from requests to the service made at that moment. The address of the service is `api.url` in `fbf-ui.toml`, at the root of the repository, or in the file that `FBF_UI_CONFIG` names. An unknown setting or a file that cannot be used stops the start.

### Rationale
Runs in the threads of the web server were lost when it restarted, finished results stayed in its memory, and its database was not the one of the CLI. One service gives one queue, one memory limit, and one place for the results.

### Rejected Alternatives
* *Calls from the browser to the service*: it accepts only local requests of its own address, and its JSON would become the contract of the pages.
* *A cache of results in the server*: reading a configuration takes less than a second, and a cache would be state again.
* *One client shared with `fbf-cli`*: D009 of that repository has the reasons.
* *A linter for the JavaScript*: its files have no syntax errors, the browser tests use the pages, and it would add Node to the tools.

---

## ADR 003: Explicit File Semantics & Path Security

### Decision
A study reaches the UI in three ways, and none is stored in the server:
1. **Upload** of a YAML file (`POST /api/v1/study/upload`) or pasted text (`/study/parse-text`).
2. **Path in the server** (`POST /api/v1/study/parse-path`), which must resolve inside the workspace root (`StudyService.workspace_root`). Paths that leave it, also with `../`, are refused with HTTP 403.
3. **File of the browser**, read with the HTML5 File API.

The UI writes no file in the server. Studies and results that last are in `fbf-api`, and an export goes to the browser ([D016](#d016-export-a-run-with-what-repeats-it)).

---

## ADR 004: Canonical Configuration Model & UI DTO Boundary

### Context
`fbf-core` defines `StudyConfiguration` as the canonical domain representation for backtest parameters.

### Decision
`fbf-core`'s `StudyConfiguration` remains the single canonical source of truth for backtest configuration. `fbf-ui` exposes Pydantic DTOs (`StudyConfigDTO`) at the API layer, adapting to/from `StudyConfiguration` via `StudyService`.

The form of `/study/edit` shows only part of a study. `StudyConfigDTO.source_yaml` carries the YAML text it was loaded from, and `StudyService` applies to it only the fields that the user changed. An edit that Core would ignore, or that the form cannot express, is refused with the field named, and the DTO refuses unknown fields. The text travels instead of the parsed YAML because JSON alters dates and numbers.

### Rationale
Prevents duplicate financial configuration models while preventing presentation/API contracts from coupling directly to internal dataclasses.

---

## ADR 005: Visualization Pipeline Architecture

### Context
Financial visualizations (cohort heatmaps, SWR curves, glidepath comparisons) require data transformation before rendering.

### Decision
All financial calculations belong to `fbf-core`, and the UI reads their results from `fbf-api`. A chart whose data must be derived (bins, units, marks) is a specification built by `fbf.ui.visualization`, as those of `/optimize`; a chart that only draws the figures of a DTO, as those of `/results/{run_id}` and `/compare`, is built in its page from that DTO. Each chart has one implementation. The UI may count, sort, group, and take percentiles of the outcomes that it received; it never judges success or calculates a rate.

```text
fbf-api answer
        │
        ▼
UI DTOs (run_service, optimization_service)
        ├── DTO figures ──► Results page ──────────────────┐
        └── Derived data ─► fbf.ui.visualization ─► Spec ──┤
                                                           ▼
                                               Client Renderer (Chart.js)
```

Financial calculations MUST NOT be implemented inside JS chart code or presentation view templates.

---

## ADR 006: The Service Owns the Data

### Decision
1. The datasets are in the data directory of `fbf-api`. The UI has no data directory and no field for one.
2. The identity of the data of a run is its `data_hash`, and that of its study, `definition_hash`, as D001 of `fbf-core` defines them. The page of the run shows both, and the chart of `/optimize` carries them.
3. A study YAML describes the study, not its data. A `dataset:` block is accepted and ignored.

### Consequences
The UI cannot run a study with data that the service does not have.

---

## D009. CI Trigger and Development Version

**Decision:** `.github/workflows/ci.yml` runs on `v*` tags and by manual start, not on
pushes or pull requests. It runs the whole gate, with the browser tests and a real `fbf-api`, and
checks the built package. The FBF packages stay at `0.1.0.dev0` until the owner releases 0.1.0.

**Why:** The shared way of working (H003 in `superagente-web`) runs CI only for releases,
because the local gate already checks each change.

**Consequence:** Between releases nothing checks Python 3.13 or a clean environment
automatically. Start the workflow by hand after a risky dependency or packaging change.

---

## D011. A Rate Search Is One Study with Both Criteria

**Decision:** `/optimize` sends one study with a fixed real withdrawal, one allocation, one horizon, the 101
rates from 0 to 10 % in steps of 0.001, and `final_value_target` 0 and 1: not depleted, and capital preserved.
Core judges both. The curve comes from the results of the run, and the highest rate for a target from
`/highest-rates` (D048 of `fbf-core`, D006 of `fbf-api`). The target is a parameter of the result, so changing it
needs no new run.

**Why:** A search is a run like any other: it survives a restart, and the CLI sees it. With 8 to 16 workers it takes about 6 seconds.

**Alternatives rejected:** Comparing final wealth with initial wealth in the UI duplicates financial logic.
`ConstantWithdrawalPolicy` withdraws a share of the current balance; in the ERN data, 100 % equity and 30 years,
it never depleted even at 6 %, so its curve would mislead. A range and a step chosen by the user, because the
standard grid covers every useful rate and gives comparable runs.

**Consequences and limits:** The highest rate is a multiple of 0.1 percentage points. A run that is not such a study answers 409
`NOT_A_RATE_SEARCH`, and its page of results shows it.

**Tests:** `tests/integration/test_real_service.py` (ERN figures: at 4 %, 2060 of 2099 cohorts not depleted and
1778 preserved), `tests/unit/test_optimize_api.py`, `tests/browser/test_optimize_playwright.py`.

---

## D012. Show One Configuration at a Time

**Decision:** `/results/{run_id}` shows one configuration: its summary, its charts, and its trajectories. The heatmap
adds the configurations that differ from it only in the horizon. Each cell is one simulation: a start cohort and a
horizon. A cohort without data for a horizon has no cell. The chart is drawn on a canvas with `chartjs-chart-matrix`.

The trajectories are those of three real cohorts, with the lowest, the median, and the highest final wealth, and of
one more that the user chooses. Among cohorts with the same final wealth, the lowest is the one that failed first.

**Why:** Success depends strongly on the parameters, so an average over them would mislead. The service calculates
the months when somebody asks: those of the 2,099 cohorts of one configuration are 132 MB and 22 seconds, and those of one
cohort, a fraction of a second.

**Alternatives rejected:** Percentiles by month over all the cohorts, because of that cost; and their lines are no cohort that
existed. A success-rate bar chart, because it loses the horizon. An HTML table, because thousands of DOM cells are
slow. Downsampling, because the exact start months that fail are the point of the chart.

**Consequences and limits:** The page needs internet access: Chart.js and the matrix plugin
load from a CDN with pinned versions.

**Tests:** `tests/unit/test_runs_api.py`, `tests/browser/test_results_playwright.py`.

---

## D013. Only This Computer

**Decision:** The server listens on the loopback address and has no authentication. It refuses, with 403, a request whose
`Host` is not `127.0.0.1` or `localhost`, and a change whose `Origin` is not one of them, with any port. A request without
`Origin`, as `curl` sends it, is accepted.

**Why:** It is a door to the runs of `fbf-api`, which does the same (its D005). A web page open in the browser of this
computer could otherwise read or cancel them.

**Consequences:** The UI cannot be used from another computer, or through a proxy that changes the `Host`. The check is a plain
ASGI middleware, because `BaseHTTPMiddleware` ends a response that an error cut as if it were whole.

**Tests:** `tests/unit/test_local_only.py`.

---

## D014. The Board Reads the Whole List Again

**Decision:** `/runs` asks for every page that the user has loaded 3 seconds after the last answer, also when no run is
active, and not while its tab is hidden. An answer requested before an action ended is discarded. The duration of a
run is the time since its first start, with its pauses.

**Why:** Runs also come from the CLI and change there, so the service is the only place that knows the list. The service
does not say how long a run was paused.

**Alternatives rejected:** Asking only for the active runs, because a run started or resumed elsewhere would not appear.

**Tests:** `tests/browser/test_runs_playwright.py`.

---

## D015. Compare Chosen Configurations

**Decision:** `/compare` compares from two to six configurations, of one run or of several, and the URL holds the choice. The
figures are those of `/runs/{uuid}/results`. The simulations are read only for the chosen configurations, to find the start months
that fail in one and not in another. A start month is a year and a month, and each pair is counted over the months that both have.

The success curve uses every configuration of one run that differs from a chosen one only in the two parameters shown.

Different currencies are refused. Other differences between the runs give a warning: data, version of Core, initial capital,
start months, and the settings of the study that are not parameters of a configuration, such as `expense_ratio`. Without the last
one, two columns with the same parameters and different figures would have no explanation.

**Why:** The articles that the studies reproduce compare a few strategies in these ways. The simulations of a whole run can be
millions, and those of a configuration are about 2,000.

**Alternatives rejected:** A ranking of the configurations of a run, which `fbf compare` gives. Comparing by the index of the cohort, because
two runs can start in different months.

**Tests:** `tests/unit/test_compare_api.py`, `tests/browser/test_compare_playwright.py`, `tests/integration/test_real_service.py`.

---

## D016. Export a Run with What Repeats It

**Decision:** `/runs/{uuid}/package` gives a completed run as a ZIP: `study.yaml`, `summary.csv` and `outcomes.csv`, equal to those of
`fbf export`, and `manifest.json`, with the run, `definition_hash`, `data_hash`, the versions, the initial capital, and the SHA-256 of each
file. Each chart is saved as an image or as its figures in CSV, and both name the run, the configuration or the parameters
shown, the versions, and the hashes.

The service keeps the definition as JSON, and `study_yaml` writes its YAML. The server reads that YAML again and compares its
`definition_hash` with that of the run. If they differ, `study_repeats_run` is false, `study_note` says why, and the package adds `definition.json`, the
exact text that the service hashed. It happens with a run of `fbf run --initial-capital`, because a study YAML has no capital.

The ZIP is written while the outcomes are read, one page at a time. An error halfway cuts the download, so that the browser reports it as failed.

**Why:** A saved result is useful only if it says what produced it. The largest article study has 6.6 million outcomes, which do not fit in memory.

**Alternatives rejected:** Only `definition.json`, because neither the editor nor the CLI loads it. A file in the server that is
downloaded when it is ready, because the server keeps no state (ADR 002). Hashes only in the name of a chart file, because names change.

**Consequence:** A new setting of `StudyConfiguration` needs a line in `study_yaml`; a test fails until it has one.

**Tests:** `tests/unit/test_export_package.py`, `tests/browser/test_export_playwright.py`, `tests/integration/test_real_service.py`.
