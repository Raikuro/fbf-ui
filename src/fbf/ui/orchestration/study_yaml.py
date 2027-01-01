"""Write the study of a run, as fbf-api gives it, as study YAML."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

import yaml

# Core leaves these settings out of a definition that has none of them.
OPTIONAL_SETTINGS: dict[str, Any] = {"loans": [], "debt_ltv_is_failure": True}
# The settings of a study whose texts can look like numbers.
_TEXTS = ("metadata", "configurations", "id", "historical_data_cutoff", "files")


def _plain(value: Any) -> Any:
    """Write the decimals of a study mapping, which are texts, as YAML numbers."""
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: item if key in _TEXTS else _plain(item) for key, item in value.items()}
    if not isinstance(value, str):
        return value
    try:
        number = Decimal(value)
    except InvalidOperation:
        return value
    integer = int(number)
    if Decimal(integer) == number:
        return integer
    floating = float(number)
    if Decimal(str(floating)) == number:
        return floating
    return value


def study_yaml(study: dict[str, Any]) -> str:
    """Return the study YAML of a study mapping of fbf-api.

    The caller compares the hashes, because a study file cannot express every definition.
    """
    return yaml.safe_dump(_plain(study), sort_keys=False, allow_unicode=True)
