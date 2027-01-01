"""Stream reproducible run packages from fbf-api."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from collections.abc import Iterable, Iterator
from copy import deepcopy
from typing import Any, cast
from uuid import UUID

from fbf.ui import __version__ as ui_version
from fbf.ui.errors import RequestError
from fbf.ui.orchestration.api_client import ApiClient, RunAnswer, ServiceError
from fbf.ui.orchestration.study_file import (
    DEFAULT_INITIAL_WEALTH,
    STUDY_ERRORS,
    define,
    load_yaml,
)
from fbf.ui.orchestration.study_yaml import study_yaml

_DATA_SERIES = frozenset({"equity", "bonds", "cpi", "cape", "ffr"})
_FILE_HASH = re.compile(r"[0-9a-f]{64}\Z")


class _Sink:
    """What the ZIP has written and the browser has not received yet."""

    def __init__(self) -> None:
        self._buffer = bytearray()

    def write(self, data: bytes) -> int:
        self._buffer.extend(data)
        return len(data)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        data = bytes(self._buffer)
        self._buffer.clear()
        return data


def _package(
    client: ApiClient,
    run: RunAnswer,
    texts: dict[str, str | bytes],
    manifest: dict[str, Any],
) -> Iterator[bytes]:
    """Yield the ZIP while it is written, one chunk of the CSV of the service at a time.

    An error ends the download halfway, so that the browser does not take the file as complete.
    """
    sink = _Sink()
    archive = zipfile.ZipFile(cast(Any, sink), "w", zipfile.ZIP_DEFLATED)
    files: dict[str, dict[str, Any]] = {}

    def write(name: str, chunks: Iterable[bytes]) -> Iterator[bytes]:
        digest = hashlib.sha256()
        size = lines = 0
        last_byte = b""
        with archive.open(name, "w", force_zip64=True) as entry:
            for data in chunks:
                entry.write(data)
                digest.update(data)
                size += len(data)
                lines += data.count(b"\n")  # no value of a CSV has a line break
                if data:
                    last_byte = data[-1:]
                yield sink.take()
        files[name] = {"sha256": digest.hexdigest(), "bytes": size}
        if name.endswith(".csv"):
            records = lines + (size > 0 and last_byte != b"\n")
            files[name]["rows"] = max(records - 1, 0)  # the header

    try:
        for name, content in texts.items():
            yield from write(
                name, [content if isinstance(content, bytes) else content.encode()]
            )
        yield from write("summary.csv", client.csv(run["uuid"], "summary"))
        yield from write("outcomes.csv", client.csv(run["uuid"], "outcomes"))
        text = json.dumps({**manifest, "files": files}, indent=2, ensure_ascii=False)
        yield from write("manifest.json", [text.encode()])
        archive.close()
        yield sink.take()
    finally:
        archive.fp = None  # otherwise an archive left halfway is closed later, with a warning


def _study_texts(
    client: ApiClient, run: RunAnswer
) -> tuple[dict[str, str | bytes], str | None, dict[str, str]]:
    """Return the files of the study, why its YAML does not repeat the run, and its capital."""
    texts: dict[str, str | bytes] = {}
    capital: dict[str, str] | None = None
    unwritable = "This version of the UI cannot write this study as YAML"
    try:
        answer = client.study(run["uuid"])
        amount = answer["initial_wealth"]
        capital = {"amount": amount, "currency": "EUR"}  # the only one of the studies
        text = study_yaml(answer["study"])
        study = load_yaml(text)
        digest = define(client, study)["definition_hash"]
        data_files = _study_data_files(study)
        packaged_study = deepcopy(study)
        if data_files:
            packaged_study["dataset"]["files"] = {
                series: f"data/{series}.csv" for series in data_files
            }
            texts.update(
                {f"data/{series}.csv": client.file(file_hash)
                 for series, file_hash in data_files.items()}
            )
        texts["study.yaml"] = (
            study_yaml(packaged_study)
            if data_files
            else text
        )
        if digest == run["definition_hash"]:
            return texts, None, capital
        if define(client, study, amount)["definition_hash"] == run["definition_hash"]:
            note = (
                f"The initial capital of this run is {amount} EUR, "
                f"and the UI runs a study with {DEFAULT_INITIAL_WEALTH} EUR. To repeat the run: "
                f"fbf run --initial-capital {amount} study.yaml"
            )
        else:
            note = "study.yaml cannot express every setting of this study."
    except ServiceError as error:
        if error.code != "study_unreadable":
            raise
        note = f"{unwritable}: {error.message}"
    except STUDY_ERRORS as error:
        note = f"{unwritable}: {error}"
    # The text that the service hashed.
    definition = client.definition(run["uuid"])
    texts["definition.json"] = json.dumps(definition, sort_keys=True, indent=2)
    config = definition.get("config")
    definition_files = config.get("data_files") if isinstance(config, dict) else None
    if isinstance(definition_files, dict):
        for series, file_hash in definition_files.items():
            if (
                series in _DATA_SERIES
                and isinstance(file_hash, str)
                and _FILE_HASH.fullmatch(file_hash)
            ):
                texts[f"data/{series}.csv"] = client.file(file_hash)
    return texts, note, capital or definition["initial_wealth"]


def _study_data_files(study: dict[str, Any]) -> dict[str, str]:
    dataset = study.get("dataset")
    files = dataset.get("files") if isinstance(dataset, dict) else None
    if not isinstance(files, dict):
        return {}
    return {
        series: file_hash
        for series, file_hash in files.items()
        if series in _DATA_SERIES
        and isinstance(file_hash, str)
        and _FILE_HASH.fullmatch(file_hash)
    }


def open_package(client: ApiClient, uuid: UUID | str) -> Iterator[bytes]:
    """Check that a run can be exported, and return its package as a stream."""
    run = client.run(uuid)
    if run["state"] != "completed":
        raise RequestError(
            409,
            "RUN_NOT_COMPLETED",
            f"Run {uuid} cannot be exported: it is {run['state']}. Only a completed run can be.",
        )
    texts, note, capital = _study_texts(client, run)
    manifest = {
        "format_version": 1,
        "run": {
            name: cast(dict[str, Any], run)[name]
            for name in ("uuid", "study_name", "created_at", "started_at", "finished_at")
        },
        "definition_hash": run["definition_hash"],
        "data_hash": run["data_hash"],
        "core_version": run["core_version"],
        "ui_version": ui_version,
        "initial_wealth": capital,
        "study_repeats_run": note is None,
        "study_note": note,
    }
    return _package(client, run, texts, manifest)
