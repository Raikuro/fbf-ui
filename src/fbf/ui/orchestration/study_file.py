"""Send a study to fbf-api, which reads it: YAML values as JSON holds them."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import yaml

from fbf.ui.orchestration.api_client import ApiClient, DefinitionAnswer, ServiceError

DEFAULT_INITIAL_WEALTH = Decimal(1000000)
# What means that a study is refused: a value or YAML that cannot be read.
STUDY_ERRORS = (
    ValueError,
    TypeError,
    ArithmeticError,
    LookupError,
    RecursionError,
    yaml.YAMLError,
)
# The largest body that the service accepts. Aliases can make a short file far larger.
_MAX_SIZE = 1024 * 1024
_FILE_HASH = re.compile(r"[0-9a-f]{64}\Z")


class _Loader(yaml.SafeLoader):
    """``SafeLoader`` that refuses merge keys which repeat aliases until memory is full."""

    def flatten_mapping(self, node: yaml.MappingNode) -> None:
        super().flatten_mapping(node)
        if len(node.value) > _MAX_SIZE // 100:
            raise ValueError("the study is too large")


def load_yaml(text: str) -> dict[str, Any]:
    """Parse YAML text and require a mapping at the document root."""
    if not text or not text.strip():
        raise ValueError("YAML content must not be empty.")
    data = yaml.load(text, Loader=_Loader)
    if not isinstance(data, dict):
        raise ValueError("Expected YAML mapping at document root.")
    return data


class _Converter:
    """Turn the values of YAML into those of JSON, naming the setting that JSON cannot hold."""

    def __init__(self) -> None:
        self._size = 0

    def _count(self, size: int) -> None:
        self._size += size
        if self._size > _MAX_SIZE:
            raise ValueError("the study is too large")

    def convert(self, value: object, setting: str) -> Any:
        name = setting or "the study"
        # Each value counts, so that aliases of empty lists are limited too.
        self._count(1)
        if isinstance(value, dict):
            for key in value:
                if not isinstance(key, str):
                    raise ValueError(f"{name} has a key that is not text: {key}")
                self._count(len(key))
            return {
                key: self.convert(item, f"{setting}.{key}" if setting else key)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self.convert(item, f"{setting}[{i}]") for i, item in enumerate(value)]
        if isinstance(value, datetime):
            raise ValueError(f"{name} must be a date without a time component")
        if isinstance(value, date):
            # Core refuses a date in these, and would take its text.
            if setting == "dataset.identifier" or setting.endswith("].id"):
                raise ValueError(f"{name} must be a text, not a date")
            value = value.isoformat()
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number")
        if value is None or isinstance(value, str | int | float):
            # Also refuses an integer with more digits than Python writes.
            self._count(len(str(value)))
            return value
        kinds: dict[type, str] = {bytes: "binary data", set: "a set", tuple: "a pair"}
        raise ValueError(f"{name} is {kinds.get(type(value), 'a value')}, which JSON cannot hold")


def define(
    client: ApiClient,
    study: object,
    initial_wealth: Decimal | str = DEFAULT_INITIAL_WEALTH,
    *,
    search_rates: bool = False,
) -> DefinitionAnswer:
    """Ask the service to read a study mapping with a capital in EUR.

    Raises ``ValueError`` if the study is refused, and ``ServiceError`` if it cannot be read now.
    """
    try:
        converted = _Converter().convert(study, "")
    except RecursionError:
        raise ValueError("the study is nested too deeply") from None
    try:
        return client.define(converted, str(initial_wealth), search_rates=search_rates)
    except ServiceError as error:
        if error.status in (400, 413, 422):
            raise ValueError(error.message) from error
        raise


def send_files(
    client: ApiClient,
    study: dict[str, Any],
    read: Callable[[str], bytes],
) -> dict[str, Any]:
    """Upload the local files of a study and return a copy containing their hashes."""
    result = deepcopy(study)
    dataset = result.get("dataset")
    if not isinstance(dataset, dict):
        return result
    files = dataset.get("files")
    if not isinstance(files, dict):
        return result

    sent: dict[str, str] = {}
    for series, value in files.items():
        if not isinstance(value, str) or _FILE_HASH.fullmatch(value):
            continue
        setting = f"dataset.files.{series}"
        if value not in sent:
            try:
                content = read(value)
            except FileNotFoundError:
                raise ValueError(f"{setting}: file not found: {value}") from None
            except IsADirectoryError:
                raise ValueError(f"{setting}: is a directory: {value}") from None
            except OSError:
                raise ValueError(f"{setting}: file is unreadable: {value}") from None
            try:
                sent[value] = client.send_file(content)
            except ServiceError as error:
                if error.status in (400, 413, 422):
                    raise ValueError(f"{setting}: {value}: {error.message}") from error
                raise
        files[series] = sent[value]
    return result
