# FBF UI — FIRE Backtesting Framework Web Interface

`fbf-ui` is the web-based user interface, application orchestration server, and interactive visualization engine for the **FIRE Backtesting Framework (FBF)**.

It provides web pages to edit studies, run them, find safe withdrawal rates (SWR), and explore their results in charts. The service `fbf-api` runs and stores the studies.

---

## Ecosystem Architecture

`fbf-ui` is a standalone repository within the FBF ecosystem, next to `fbf-core`, `fbf-api`, and `fbf-cli`:

```text
parent/
├── fbf-core/    # Simulation engine & research library
├── fbf-api/     # Service that runs and stores the studies
├── fbf-cli/     # Terminal command-line delivery mechanism
└── fbf-ui/      # Web interface & visualization
```

`fbf-ui` is a client of `fbf-api`, as `fbf-cli` is, and uses `fbf-core` only to read and write studies.

---

## Features

- **Canonical Configuration Editing**: Seamless YAML loading, validation, and structured configuration DTO mapping via `fbf-core`.
- **Charts**: Cohort × horizon heatmap, wealth distribution, failure timeline, and trajectories of stored results; SWR curve and terminal wealth histogram at `/optimize`; configurations of one run or of several side by side at `/compare`. See the [catalog](docs/VISUALIZATION_CATALOG.md).
- **Runs**: `/runs` lists those of the service, also the ones sent with the CLI. They continue if the UI stops.
- **Reproducibility**: A run records the hash of its study and of its data, and the version of Core. It can be exported with its study and its results, and each chart as an image or CSV.

---

## Development Setup

### 1. Prerequisites
- Python ≥ 3.13
- Sibling checkout of `fbf-core`
- [`fbf-api`](https://github.com/Raikuro/fbf-api) running, to validate and run studies. Its README says how to start it.

### 2. Environment Installation

```bash
# Create virtual environment
python3.13 -m venv .venv
source .venv/bin/activate

# Install fbf-core in editable mode first, followed by fbf-ui with dev dependencies
pip install -e ../fbf-core -e .[dev]

# Install the browser that the tests use
playwright install chromium
```

### 3. Quality Gate Commands

Run the full quality gate before handing over a change:

```bash
tools/check.sh                  # linting, strict types, and all tests
tools/check.sh tests/contract   # the same, with only the boundary contracts
```

Rules for contributors and agents are in [AGENTS.md](AGENTS.md). The current state is in
[HANDOFF.md](HANDOFF.md), and open work is in
[improvements/](improvements/README.md).

### 4. Running the Web Server

The address of the service is in [`fbf-ui.toml`](fbf-ui.toml), or in the file that `FBF_UI_CONFIG` names.
Restart the UI after changing it.

```bash
# Run via console entry point
fbf-ui

# Or run via uvicorn directly
uvicorn fbf.ui.main:app --reload --port 8000
```

Health check endpoint: `http://localhost:8000/api/v1/health`

---

## License

MIT License. See [LICENSE](LICENSE) for details.
