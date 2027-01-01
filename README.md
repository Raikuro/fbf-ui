# FBF UI — FIRE Backtesting Framework Web Interface

`fbf-ui` is the web interface of the **FIRE Backtesting Framework (FBF)**: web pages to edit
studies, run them, find safe withdrawal rates (SWR), and explore their results in charts.

It is a client, over HTTP, of the service `fbf-api`, which reads, runs, and stores the studies,
as `fbf-cli` is. It does not need `fbf-core`. See [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Features

- **Study editor**: loads a YAML study, edits it in a form, and exports it. A study can name its
  own CSV files for data series, and each file replaces that series. They must be inside the folder where
  `fbf-ui` runs. Load such a study by its path: a file chosen in the browser, or pasted text, has no folder,
  so its paths are taken from that folder.
- **Charts** of the results of a run, of a rate search at `/optimize`, and of configurations side by side at `/compare`. See the [catalog](docs/VISUALIZATION_CATALOG.md).
- **Runs**: `/runs` lists those of the service, also the ones sent with the CLI. They continue if the UI stops.
- **Export**: a completed run with its study, its data files, and its results, and each chart as
  an image or CSV.

---

## Installation

| Needs | For |
|---|---|
| Python 3.14 or later | |
| PyYAML | Reading and writing the studies |
| FastAPI, Uvicorn, Pydantic, Jinja2 | The server and its pages |
| A running [`fbf-api`](https://github.com/Raikuro/fbf-core#readme) | Loading, checking, running, and storing the studies |

The package is not published yet, so install it from a checkout:

```bash
python3 -m venv .venv
source .venv/bin/activate      # fish: source .venv/bin/activate.fish
pip install -e .
```

---

## Run

Start [`fbf-api`](https://github.com/Raikuro/fbf-core#readme) first, as its README explains. Then, in the
environment of the installation:

```bash
fbf-ui
```

Open `http://127.0.0.1:8000`. To start it again by itself after every change in the code, for development:

```bash
uvicorn fbf.ui.main:app --reload --port 8000
```

The address of the service is in [`fbf-ui.toml`](fbf-ui.toml), or in the file that `FBF_UI_CONFIG`
names. Restart the UI after changing it. The health check is
`http://127.0.0.1:8000/api/v1/health`.

---

## Development

```bash
pip install -e ".[dev]"
playwright install chromium     # the browser of the tests
tools/check.sh                  # linting, strict types, and all tests
```

Rules for contributors and agents are in [AGENTS.md](AGENTS.md). The current state is in
[HANDOFF.md](HANDOFF.md), and open work is in
[improvements/](improvements/README.md).

---

## License

MIT License. See [LICENSE](LICENSE) for details.
