"""Convert an fbf-api study definition into reproducible study YAML."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

import yaml
from fbf.core.study import StudyDefinition

# Core leaves these settings out of a definition that has none of them.
OPTIONAL_SETTINGS: dict[str, Any] = {"loans": [], "debt_ltv_is_failure": True}


def _plain(value: Any) -> Any:
    """Write the numbers and dates of a study mapping as YAML has them."""
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, Decimal):
        return value
    integer = int(value)
    if Decimal(integer) == value:
        return integer
    floating = float(value)
    if Decimal(str(floating)) == value:
        return floating
    return format(value, "f")


def study_yaml(definition: dict[str, Any]) -> str:
    """Return the study YAML of a definition of fbf-api.

    Raises ``ValueError`` if Core cannot read the definition. The caller compares the
    hashes, because a study file cannot express every definition.
    """
    config = StudyDefinition.from_text(json.dumps(definition)).config
    return yaml.safe_dump(_plain(config.to_mapping()), sort_keys=False, allow_unicode=True)
