"""Start the UI's real service in Docker and talk to the UI API."""

from __future__ import annotations

import io
import json
import os
import shutil
import socket
import subprocess
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx2
import pytest

_PRIMARY = Path(__file__).resolve().parents[2] / "fbf-core"
# The checkout of fbf-core that has the service, and the data that the tests copy.
_CORE = (
    Path(os.environ["FBF_CORE_SRC"]).resolve().parent
    if os.environ.get("FBF_CORE_SRC")
    else _PRIMARY
)
_SERVICE = _CORE / "api"
# A worktree of fbf-core uses the environment of the primary checkout, unless it has its own.
_COMMANDS = next(
    (
        commands
        for checkout in (_CORE, _PRIMARY)
        if (commands := checkout / "api" / ".venv" / "bin").joinpath("fbf-api").exists()
    ),
    None,
)
_DATA_DIR = _CORE / "data" / "inputs" / "ern"
STUDY_FILES = sorted((_CORE / "examples" / "studies").glob("*.yaml"))
_DEADLINE_SECONDS = 60

if _COMMANDS is None or not _DATA_DIR.is_dir():
    pytest.skip("needs a checkout of fbf-core with api/.venv and its data", allow_module_level=True)

# Both end when the input is closed, which also happens if the tests are killed.
_SERVICE_SCRIPT = """
export FBF_API_DATABASE_URL="$FBF_API_TEST_DATABASE_URL"
declare -A pids=()
mark() { printf '%s\\n' "$1" >> "$FBF_TEST_SERVICE_EVENTS"; }
start() {
    local name="$1"
    if [[ -n "${pids[$name]:-}" ]] && kill -0 "${pids[$name]}" 2>/dev/null; then
        mark "started $name"
        return
    fi
    fbf-api "$name" &
    pids[$name]=$!
    mark "started $name"
}
stop() {
    local name="$1"
    local pid="${pids[$name]:-}"
    if [[ -n "$pid" ]]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
        unset 'pids[$name]'
    fi
    mark "stopped $name"
}
start serve
start work
while read -r action name; do
    case "$action" in
        start) start "$name" ;;
        stop) stop "$name" ;;
    esac
done
for pid in "${pids[@]}"; do
    kill "$pid" 2>/dev/null || true
done
wait
"""
# 132 cohorts of 30 years, and fewer of 60 because the last ones have no data.
_STUDY = """\
metadata: {name: Two horizons}
cohorts: {horizon_years: [30, 60], start_date: 1960-01-01, end_date: 1970-12-01}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.60, 0.75]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
"""


class RealService:
    """The service process and the lines that start and stop its two parts."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.data_dir = directory / "data"
        shutil.copytree(_DATA_DIR, self.data_dir)
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self._log_path = directory / "service.log"
        self._events_path = directory / "events.log"
        settings = directory / "fbf-api.toml"
        settings.write_text(
            f"data_dir = {json.dumps(str(self.data_dir))}\nport = {port}\n"
            "memory_limit_mb = 2048\nmax_workers = 4\n"
        )
        environment = os.environ | {
            "FBF_API_CONFIG": str(settings),
            "FBF_TEST_SERVICE_EVENTS": str(self._events_path),
            "PATH": f"{_COMMANDS}:{os.environ['PATH']}",
            # Not the one of the tests, which has the UI.
            "PYTHONPATH": f"{_SERVICE / 'src'}:{_CORE / 'src'}",
        }
        self._output = self._log_path.open("wb")
        self._process = subprocess.Popen(
            [_SERVICE / "tools" / "test-database.sh", "bash", "-c", _SERVICE_SCRIPT],
            stdin=subprocess.PIPE,
            stdout=self._output,
            stderr=self._output,
            env=environment,
        )

    def log_text(self) -> str:
        return self._log_path.read_text(errors="replace")

    def wait_until(self, check: Callable[[], bool], description: str) -> None:
        end = time.monotonic() + _DEADLINE_SECONDS
        while not check():
            assert time.monotonic() < end, f"{description}\n{self.log_text()}"
            assert self._process.poll() is None, f"{description}\n{self.log_text()}"
            time.sleep(0.2)

    def _marker_count(self, marker: str) -> int:
        if not self._events_path.exists():
            return 0
        return self._events_path.read_text().splitlines().count(marker)

    def _command(self, action: str, name: str) -> None:
        verb = "started" if action == "start" else "stopped"
        marker = f"{verb} {name}"
        before = self._marker_count(marker)
        assert self._process.stdin is not None
        self._process.stdin.write(f"{action} {name}\n".encode())
        self._process.stdin.flush()
        self.wait_until(
            lambda: self._marker_count(marker) > before,
            f"fbf-api did not {action} {name}",
        )

    def start_serve(self) -> None:
        self._command("start", "serve")

    def stop_serve(self) -> None:
        self._command("stop", "serve")

    def start_work(self) -> None:
        self._command("start", "work")

    def stop_work(self) -> None:
        self._command("stop", "work")

    def close(self) -> None:
        try:
            self._process.communicate(timeout=_DEADLINE_SECONDS)
        finally:
            self._output.close()


@contextmanager
def real_service(directory: Path) -> Iterator[RealService]:
    service = RealService(directory)
    try:
        yield service
    finally:
        service.close()


def _get(ui: httpx2.Client, path: str) -> Any:
    response = ui.get(f"/api/v1{path}")
    assert response.status_code == 200, response.text
    return response.json()


def _post(ui: httpx2.Client, path: str, body: dict[str, Any], status: int = 200) -> Any:
    response = ui.post(f"/api/v1{path}", json=body)
    assert response.status_code == status, response.text
    return response.json()


def _create_run(ui: httpx2.Client, text: str) -> str:
    form = _post(ui, "/study/parse-text", {"yaml_content": text})
    return str(_post(ui, "/runs", form, 201)["uuid"])


def _completed(ui: httpx2.Client, uuid: str) -> None:
    end = time.monotonic() + _DEADLINE_SECONDS
    while (run := _get(ui, f"/runs/{uuid}"))["state"] != "completed":
        assert run["state"] in ("queued", "running"), run
        assert time.monotonic() < end, run
        time.sleep(0.2)


def _package(ui: httpx2.Client, uuid: str) -> dict[str, str]:
    response = ui.get(f"/api/v1/runs/{uuid}/package")
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return {name: archive.read(name).decode() for name in archive.namelist()}
