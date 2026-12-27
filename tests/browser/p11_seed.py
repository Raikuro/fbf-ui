"""Deterministic P11 database seeding for browser tests."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import date

from fbf.core.persistence.studies.sqlite.schema import ALL_DDL, INDEX_DDL, SCHEMA_VERSION

RESULT_ID = "f753411d-35eb-422a-a6c9-4b95a1c9c439"
_NOW = "2026-01-01T00:00:00Z"


def _stable_int(value: str) -> int:
    digest = hashlib.sha256(value.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def _canonical_json(data: dict[str, object]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _new_id() -> str:
    return str(uuid.uuid4())


def _stats_json(success: bool, failure_month: int | None, wealth: int) -> str:
    return _canonical_json(
        {
            "final_wealth_amount": f"{wealth}.00",
            "final_wealth_currency": "EUR",
            "max_drawdown": 0.05,
            "success": success,
            "failure_month": failure_month,
            "failure_state": None if success else "depleted",
            "months_simulated": 360,
            "execution_time_seconds": 0.01,
        }
    )


def seed_p11_database(
    conn: sqlite3.Connection,
    cohorts: list[date],
    equity_allocations: list[float],
    withdrawal_rates: list[float],
    horizon_years: list[int],
    *,
    result_id: str = RESULT_ID,
    experiment_name: str = "p11-browser",
) -> str:
    """Seed deterministic P11 data and return the result id."""
    for statement in (*ALL_DDL, *INDEX_DDL):
        conn.execute(statement)
    conn.execute(
        "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
        (SCHEMA_VERSION, "2026-01-01T00:00:00+00:00"),
    )

    experiment_id = _new_id()
    plan_id = _new_id()

    conn.execute(
        "INSERT INTO experiments (experiment_id, name, revision, description, "
        "dataset_identifier, horizon_months, initial_wealth, "
        "initial_wealth_currency, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            experiment_id,
            experiment_name,
            "v1",
            "Deterministic P11 browser fixture",
            None,
            721,
            "1000000",
            "EUR",
            _NOW,
            _NOW,
        ),
    )

    cohort_ids: list[str] = []
    for cohort_date in cohorts:
        cohort_id = _new_id()
        cohort_ids.append(cohort_id)
        conn.execute(
            "INSERT INTO cohorts (cohort_id, experiment_id, start_date, "
            "cohort_ref, created_at) VALUES (?, ?, ?, ?, ?)",
            (cohort_id, experiment_id, cohort_date.isoformat(), cohort_date.isoformat(), _NOW),
        )

    param_config_ids: dict[tuple[float, float, int], str] = {}
    for equity in equity_allocations:
        for rate in withdrawal_rates:
            for horizon in horizon_years:
                params = {
                    "equity_allocation": equity,
                    "withdrawal_rate": rate,
                    "horizon_years": horizon,
                }
                params_json = _canonical_json(params)
                params_hash = _sha256(params_json)
                existing = conn.execute(
                    "SELECT param_config_id FROM parameter_configurations "
                    "WHERE params_hash = ?",
                    (params_hash,),
                ).fetchone()
                if existing is None:
                    param_config_id = _new_id()
                    conn.execute(
                        "INSERT INTO parameter_configurations "
                        "(param_config_id, params_json, params_hash, created_at) "
                        "VALUES (?, ?, ?, ?)",
                        (param_config_id, params_json, params_hash, _NOW),
                    )
                else:
                    param_config_id = str(existing[0])
                param_config_ids[(equity, rate, horizon)] = param_config_id

    empty_hash = _sha256("{}")
    allocation_policy_id = _policy_id(conn, "allocation", empty_hash)
    withdrawal_policy_id = _policy_id(conn, "withdrawal", empty_hash)

    unit_count = (
        len(cohorts)
        * len(equity_allocations)
        * len(withdrawal_rates)
        * len(horizon_years)
    )
    conn.execute(
        "INSERT INTO research_plans "
        "(plan_id, experiment_id, created_at, unit_count, status) "
        "VALUES (?, ?, ?, ?, ?)",
        (plan_id, experiment_id, _NOW, unit_count, "completed"),
    )

    units_per_selector = len(cohorts) * len(horizon_years)
    unit_index = 0
    for cohort_index, cohort_id in enumerate(cohort_ids):
        for equity_index, equity in enumerate(equity_allocations):
            for rate_index, rate in enumerate(withdrawal_rates):
                success_quota = max(
                    0, units_per_selector - rate_index * 4 - equity_index
                )
                for horizon_index, horizon in enumerate(horizon_years):
                    unit_id = _new_id()
                    conn.execute(
                        "INSERT INTO planned_units "
                        "(unit_id, plan_id, unit_index, cohort_id, "
                        "param_config_id, allocation_policy_id, "
                        "withdrawal_policy_id, initial_portfolio_json, "
                        "final_value_target, dataset_start_date, horizon_months) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            unit_id,
                            plan_id,
                            unit_index,
                            cohort_id,
                            param_config_ids[(equity, rate, horizon)],
                            allocation_policy_id,
                            withdrawal_policy_id,
                            "{}",
                            None,
                            cohorts[cohort_index].isoformat(),
                            horizon * 12 + 1,
                        ),
                    )

                    key = f"{cohort_index}-{equity}-{rate}-{horizon}"
                    unit_position = cohort_index * len(horizon_years) + horizon_index
                    success = unit_position < success_quota
                    failure_month = None if success else (_stable_int(f"fail-{key}") % 360) + 1
                    wealth = 500_000 + _stable_int(f"wealth-{key}") % 1_000_000
                    conn.execute(
                        "INSERT INTO simulation_results "
                        "(execution_result_id, unit_index, month_index, "
                        "monthly_payload_json, statistics_payload_json, "
                        "final_month) VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            result_id,
                            unit_index,
                            0,
                            '{"dummy":true}',
                            _stats_json(success, failure_month, wealth),
                            1,
                        ),
                    )
                    unit_index += 1

    conn.execute(
        "INSERT INTO execution_results "
        "(result_id, plan_id, executed_at, duration_seconds, "
        "success_count, failure_count, total_units) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (result_id, plan_id, _NOW, 1.0, 0, 0, unit_index),
    )
    conn.commit()
    return result_id


def _policy_id(conn: sqlite3.Connection, policy_type: str, params_hash: str) -> str:
    existing = conn.execute(
        "SELECT policy_id FROM policies WHERE policy_type = ? AND params_hash = ?",
        (policy_type, params_hash),
    ).fetchone()
    if existing is not None:
        return str(existing[0])

    policy_id = _new_id()
    conn.execute(
        "INSERT INTO policies "
        "(policy_id, policy_type, params_json, params_hash, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (policy_id, policy_type, "{}", params_hash, _NOW),
    )
    return policy_id
