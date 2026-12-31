"""Stream reproducible run packages from fbf-api."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from collections.abc import Iterable, Iterator
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

import yaml
from fbf.core import StudyConfiguration, StudyDefinition
from fbf.core.domain import Currency, Money

from fbf.ui import __version__ as ui_version
from fbf.ui.errors import RequestError
from fbf.ui.orchestration.api_client import ApiClient, ConfigurationAnswer, RunAnswer
from fbf.ui.orchestration.study_service import CORE_ERRORS, DEFAULT_INITIAL_WEALTH
from fbf.ui.orchestration.study_yaml import study_yaml

_SUMMARY_FIELDS = (
    "simulations",
    "successes",
    "success_rate",
    "lowest_final_wealth",
    "median_final_wealth",
    "highest_final_wealth",
    "currency",
)
_OUTCOME_FIELDS = (
    "cohort_index",
    "cohort_date",
    "success",
    "failure_month",
    "failure_state",
    "final_wealth",
    "max_drawdown",
    "months_simulated",
)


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


def _csv_value(value: Any) -> str:
    if value is None:
        return ""
    return str(value).lower() if isinstance(value, bool) else str(value)


def _csv_bytes(rows: Iterable[Iterable[Any]]) -> bytes:
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerows([_csv_value(value) for value in row] for row in rows)
    return text.getvalue().encode()


def _csv_pages(
    client: ApiClient, uuid: UUID | str, configurations: list[ConfigurationAnswer]
) -> tuple[Iterator[tuple[int, bytes]], Iterator[tuple[int, bytes]]]:
    """Return the pages of the summary and of the outcomes, each with its number of rows.

    The columns are those of ``fbf export``.
    """
    names = list(dict.fromkeys(name for item in configurations for name in item["parameters"]))
    parameters = {
        item["configuration_index"]: [item["parameters"].get(name) for name in names]
        for item in configurations
    }

    def summary() -> Iterator[tuple[int, bytes]]:
        rows: list[list[Any]] = [["configuration_index", *names, *_SUMMARY_FIELDS]]
        for item in configurations:
            index, simulations = item["configuration_index"], item["simulations"]
            rate = round(item["successes"] / simulations, 4) if simulations else None
            figures: dict[str, Any] = {**item, "success_rate": rate}
            rows.append([index, *parameters[index], *(figures[name] for name in _SUMMARY_FIELDS)])
        yield len(configurations), _csv_bytes(rows)

    def outcomes() -> Iterator[tuple[int, bytes]]:
        yield 0, _csv_bytes([["configuration_index", *names, *_OUTCOME_FIELDS]])
        expected = sum(item["simulations"] for item in configurations)
        received = 0
        for page in client.outcome_pages(uuid):
            received += len(page)
            yield len(page), _csv_bytes(
                [
                    outcome["configuration_index"],
                    *parameters[outcome["configuration_index"]],
                    *(cast(dict[str, Any], outcome)[name] for name in _OUTCOME_FIELDS),
                ]
                for outcome in page
            )
        if received != expected:
            raise RuntimeError(f"run {uuid} has {expected} outcomes, and {received} arrived")

    return summary(), outcomes()


def _package(
    client: ApiClient,
    run: RunAnswer,
    configurations: list[ConfigurationAnswer],
    texts: dict[str, str],
    manifest: dict[str, Any],
) -> Iterator[bytes]:
    """Yield the ZIP while it is written, one page of outcomes at a time.

    An error ends the download halfway, so that the browser does not take the file as complete.
    """
    sink = _Sink()
    archive = zipfile.ZipFile(cast(Any, sink), "w", zipfile.ZIP_DEFLATED)
    files: dict[str, dict[str, Any]] = {}

    def write(name: str, pages: Iterable[tuple[int, bytes]]) -> Iterator[bytes]:
        digest = hashlib.sha256()
        size = rows = 0
        with archive.open(name, "w", force_zip64=True) as entry:
            for count, data in pages:
                entry.write(data)
                digest.update(data)
                size += len(data)
                rows += count
                yield sink.take()
        files[name] = {"sha256": digest.hexdigest(), "bytes": size}
        if name.endswith(".csv"):
            files[name]["rows"] = rows

    try:
        for name, text in texts.items():
            yield from write(name, [(0, text.encode())])
        summary, outcomes = _csv_pages(client, run["uuid"], configurations)
        yield from write("summary.csv", summary)
        yield from write("outcomes.csv", outcomes)
        text = json.dumps({**manifest, "files": files}, indent=2, ensure_ascii=False)
        yield from write("manifest.json", [(0, text.encode())])
        archive.close()
        yield sink.take()
    finally:
        archive.fp = None  # otherwise an archive left halfway is closed later, with a warning


def _study_texts(
    run: RunAnswer, definition: dict[str, Any]
) -> tuple[dict[str, str], str | None]:
    """Return the files of the study, and why its YAML does not repeat the run, if so."""
    texts: dict[str, str] = {}
    try:
        text = study_yaml(definition)
        config = StudyConfiguration.from_mapping(yaml.safe_load(text))
        texts["study.yaml"] = text
        default = Money(DEFAULT_INITIAL_WEALTH, Currency.EUR)
        if StudyDefinition(config, default).definition_hash == run["definition_hash"]:
            return texts, None
        wealth = definition["initial_wealth"]
        capital = Money(Decimal(wealth["amount"]), Currency(wealth["currency"]))
        if StudyDefinition(config, capital).definition_hash == run["definition_hash"]:
            note = (
                f"The initial capital of this run is {wealth['amount']} {wealth['currency']}, "
                f"and the UI runs a study with {DEFAULT_INITIAL_WEALTH} EUR. To repeat the run: "
                f"fbf run --initial-capital {wealth['amount']} study.yaml"
            )
        else:
            note = "study.yaml cannot express every setting of this study."
    except CORE_ERRORS as error:
        note = f"This version of the UI cannot write this study as YAML: {error}"
    # The text that the service hashed.
    texts["definition.json"] = json.dumps(definition, sort_keys=True, indent=2)
    return texts, note


def open_package(client: ApiClient, uuid: UUID | str) -> Iterator[bytes]:
    """Check that a run can be exported, and return its package as a stream."""
    run = client.run(uuid)
    if run["state"] != "completed":
        raise RequestError(
            409,
            "RUN_NOT_COMPLETED",
            f"Run {uuid} cannot be exported: it is {run['state']}. Only a completed run can be.",
        )
    configurations = client.results(uuid)["configurations"]
    definition = client.definition(uuid)
    texts, note = _study_texts(run, definition)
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
        "initial_wealth": definition["initial_wealth"],
        "study_repeats_run": note is None,
        "study_note": note,
    }
    return _package(client, run, configurations, texts, manifest)
