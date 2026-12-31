"""Tests for exporting repeatable run packages."""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import socket
import threading
import tracemalloc
import zipfile
from collections.abc import Iterator
from dataclasses import fields
from decimal import Decimal
from typing import Any, cast
from uuid import UUID as UUIDType

import pytest
import uvicorn
import yaml
from fastapi.testclient import TestClient
from fbf.core import StudyConfiguration, StudyDefinition
from fbf.core.domain import Currency, Money
from support import UUID, FakeService, run_answer

from fbf.ui import __version__ as ui_version
from fbf.ui.main import create_app
from fbf.ui.orchestration.api_client import (
    ApiClient,
    OutcomeAnswer,
    ResultsAnswer,
    RunAnswer,
)
from fbf.ui.orchestration.export_service import open_package
from fbf.ui.orchestration.study_service import DEFAULT_INITIAL_WEALTH
from fbf.ui.orchestration.study_yaml import study_yaml
from fbf.ui.settings import Settings

_STUDY_YAMLS = (
    """\
metadata: {name: Equity grid, description: A grid, version: '1'}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.4, 0.6]}
withdrawal_policy: {type: ConstantWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
""",
    """\
metadata: {name: Explicit allocations}
allocation_policy:
  type: BuyAndHoldAllocationPolicy
  allocations: {stocks: 0.6, bonds: 0.4}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
""",
    """\
metadata: {name: Glidepath axes}
allocation_policy:
  type: GlidepathAllocationPolicy
  start_equity: [0.3, 0.4]
  end_equity: [0.7, 0.8]
  slope: [0.1]
  mode: [linear, exponential]
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
""",
    """\
metadata: {name: Explicit configurations}
allocation_policy:
  type: GlidepathAllocationPolicy
  configurations:
    - {type: ConstantAllocationPolicy, equity_allocation: 0.6}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
""",
    """\
metadata: {name: Experiments}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy}
experiments:
  - {id: low, withdrawal_rate: 0.03, final_value_target: 100000}
  - {id: high, withdrawal_rate: 0.05, final_value_target: 200000}
cohorts: {horizon_years: [30]}
""",
    """\
metadata: {name: Targets and frequency, description: Annual withdrawals}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy:
  type: FixedRealWithdrawalPolicy
  withdrawal_rate: [0.04]
  frequency: annual
cohorts: {horizon_years: [30]}
final_value_target: [100000, 200000]
expense_ratio: 0.005
""",
    """\
metadata: {name: Contributions}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
omy:
  contribution_amount: 100
  equity_weight: 0.6
  bond_weight: 0.4
  original_initial_wealth: 1000
  duration_months: 12
social_security: {monthly_amount: 1500, start_year: 67}
""",
    """\
metadata: {name: Debt}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: Part52WithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
debt:
  interest_rate: 0.025
  borrow_pct: 0.4
  drawdown_threshold: 0.2
  ltv_limit: 0.7
  ltv_enforcement: false
  ltv_is_failure: false
  repays: false
  interest_rate_is_real: true
""",
    """\
metadata: {name: Debt with a variable rate}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: Part49WithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
debt:
  loan_draw_rate: 0.03
  variable_rate: {reference: federal_funds, spread: 0.01, inflation_adjustment: 0.02}
""",
    """\
metadata: {name: Debt lists}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: Part52WithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
debt:
  interest_rate: [0.02, 0.03]
  borrow_pct: [0.2, 0.4]
  drawdown_threshold: [0.1, 0.2]
""",
    """\
metadata: {name: Debt on track}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: Part52WithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
debt:
  interest_rate: 0.03
  on_track: {portfolio_return: 0.05, loan_rate: 0.03, final_value_target: 100000}
""",
    """\
metadata: {name: Projected}
dataset:
  historical_data_cutoff: '2020-12-31'
  projection:
    end_date: '2050-12-31'
    phase_months: 60
    equity: {annual_real_return: 0.05, annual_real_return_after: 0.03}
    bonds: {annual_real_return: 0.02, annual_real_return_after: 0.01}
    inflation: {mode: constant, annual_rate: 0.025}
    ffr: {policy: constant_rate, constant_rate: 0.03}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.6]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts:
  horizon_years: [35]
  cohort_horizon_years: 10
  start_date: '2000-01-01'
  end_date: '2020-01-01'
""",
    """\
metadata: {name: Loans to invest}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [1.2, 1.5]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
loans:
  - {amount: 0.3, interest_rate: 0.025, interest_rate_is_real: true, repayment: instalments,
     term_years: 30, ltv_enforcement: false, ltv_is_failure: false}
  - {amount: 0.2, interest_rate: 0.04, repayment: at_end,
     ltv_enforcement: true, ltv_is_failure: false, ltv_limit: 0.5}
""",
    """\
metadata: {name: Loans with a variable rate}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [1.2, 1.5]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
loans:
  - {amount: 0.3, variable_rate: {reference: federal_funds, spread: 0.01}, repayment: instalments,
     term_years: 30, review_months: 12, ltv_enforcement: false, ltv_is_failure: false}
  - {amount: 0.2, interest_rate: 0.04, repayment: at_end,
     ltv_enforcement: true, ltv_is_failure: false, ltv_limit: 0.5}
""",
)


def _definition(text: str, amount: str = "1000000") -> dict[str, Any]:
    config = StudyConfiguration.from_mapping(yaml.safe_load(text))
    definition = StudyDefinition(
        config, Money(Decimal(amount), Currency.EUR)
    )
    return cast(dict[str, Any], json.loads(definition.to_text()))


@pytest.mark.parametrize("raw_yaml", _STUDY_YAMLS)
def test_study_yaml_round_trips_all_supported_mappings(raw_yaml: str) -> None:
    original = StudyConfiguration.from_mapping(yaml.safe_load(raw_yaml))
    definition = json.loads(
        StudyDefinition(
            original, Money(DEFAULT_INITIAL_WEALTH, Currency.EUR)
        ).to_text()
    )

    exported = study_yaml(definition)
    restored = StudyConfiguration.from_mapping(yaml.safe_load(exported))

    assert StudyDefinition(
        restored, Money(DEFAULT_INITIAL_WEALTH, Currency.EUR)
    ).definition_hash == StudyDefinition(
        original, Money(DEFAULT_INITIAL_WEALTH, Currency.EUR)
    ).definition_hash


def test_study_yaml_covers_every_configuration_dataclass_field() -> None:
    baseline_yaml = """\
metadata: {name: Baseline}
allocation_policy: {type: ConstantAllocationPolicy, equity_allocation: [0.5]}
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
"""
    baseline = _definition(baseline_yaml)["config"]
    non_default: set[str] = set()
    for raw_yaml in _STUDY_YAMLS:
        config = _definition(raw_yaml)["config"]
        non_default.update(
            key
            for key, value in config.items()
            if key not in baseline or value != baseline[key]
        )

    assert non_default == {field.name for field in fields(StudyConfiguration)}


def test_study_yaml_covers_every_nested_field() -> None:
    projected = next(text for text in _STUDY_YAMLS if "projection:" in text)
    default = _definition(_STUDY_YAMLS[0] + "dataset: {}\n")["config"]["projection_config"]
    changed = _definition(projected)["config"]["projection_config"]
    for name in ("inflation", "ffr"):
        assert all(changed[name][key] != value for key, value in default[name].items())
    assert all(changed[key] != value for key, value in default.items())

    on_track = next(text for text in _STUDY_YAMLS if "on_track:" in text)
    rule = _definition(on_track)["config"]["debt_on_track"]
    assert set(rule) == {"portfolio_return", "loan_rate", "final_value_target"}
    experiments = next(text for text in _STUDY_YAMLS if "experiments:" in text)
    for item in _definition(experiments)["config"]["experiments"]:
        assert set(item) == {"id", "withdrawal_rate", "final_value_target"}
    loans = next(text for text in _STUDY_YAMLS if "loans:" in text)
    assert set(_definition(loans)["config"]["loans"][0]) == {
        "amount",
        "interest_rate",
        "interest_rate_is_real",
        "repayment",
        "term_years",
        "ltv_enforcement",
        "ltv_is_failure",
        "ltv_limit",
    }
    variable = next(text for text in _STUDY_YAMLS if "review_months:" in text)
    first, second = _definition(variable)["config"]["loans"]
    assert set(first) - set(_definition(loans)["config"]["loans"][0]) == {
        "variable_rate",
        "review_months",
    }
    assert set(first["variable_rate"]) == {"reference", "spread"}
    assert second["variable_rate"] is None


def test_decimal_precision_is_retained_and_exact_rate_is_numeric() -> None:
    definition = _definition(
        """\
metadata: {name: Precision}
allocation_policy:
  type: ConstantAllocationPolicy
  equity_allocation: ['0.333333333333333333', '0.04']
withdrawal_policy: {type: FixedRealWithdrawalPolicy, withdrawal_rate: [0.04]}
cohorts: {horizon_years: [30]}
"""
    )

    output = yaml.safe_load(study_yaml(definition))
    rates = output["allocation_policy"]["equity_allocation"]

    assert rates == ["0.333333333333333333", 0.04]
    assert type(rates[1]) is float


def test_api_client_outcome_pages_are_lazy_and_omit_missing_configuration(
    service: FakeService,
) -> None:
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [_outcome(0, 0)], "next": "cursor"},
    )
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [_outcome(1, 1)], "next": None},
    )
    pages = ApiClient(service.url).outcome_pages(UUID)

    assert service.requests == []
    assert next(pages)[0]["cohort_index"] == 0
    assert "configuration_index" not in service.requests[0].query
    assert service.requests[0].query["limit"] == "10000"
    assert next(pages)[0]["cohort_index"] == 1
    assert service.requests[1].query["after"] == "cursor"


def _configuration(
    index: int, parameters: dict[str, Any], simulations: int, **changes: Any
) -> dict[str, Any]:
    return {
        "configuration_index": index,
        "parameters": parameters,
        "simulations": simulations,
        "successes": 1,
        "lowest_final_wealth": "0",
        "median_final_wealth": "500000",
        "highest_final_wealth": "1000000",
        "currency": "EUR",
    } | changes


def _outcome(
    index: int, cohort: int, **changes: Any
) -> OutcomeAnswer:
    return {
        "configuration_index": index,
        "cohort_index": cohort,
        "cohort_date": f"200{cohort}-01-01",
        "success": cohort % 2 == 0,
        "failure_month": None if cohort % 2 == 0 else 12,
        "failure_state": None if cohort % 2 == 0 else "depleted",
        "final_wealth": str(100000 + cohort),
        "max_drawdown": 0.25,
        "months_simulated": 360,
    } | changes  # type: ignore[return-value]


class PackageClient(ApiClient):
    def __init__(
        self,
        definition: dict[str, Any],
        configurations: list[dict[str, Any]],
        pages: list[list[OutcomeAnswer]] | None = None,
        state: str = "completed",
        results_complete: bool = True,
        page_error: Exception | None = None,
    ) -> None:
        self.run_answer: RunAnswer = run_answer(state=state)  # type: ignore[assignment]
        self.definition_answer = definition
        self.results_answer: ResultsAnswer = {
            "complete": results_complete,
            "configurations": configurations,  # type: ignore[typeddict-item]
        }
        self.pages = pages or []
        self.page_error = page_error
        self.page_requests: list[int] = []
        self._uuid = UUID

    def run(self, uuid: UUIDType | str) -> RunAnswer:
        del uuid
        return self.run_answer

    def results(self, uuid: UUIDType | str) -> ResultsAnswer:
        del uuid
        return self.results_answer

    def definition(self, uuid: UUIDType | str) -> dict[str, Any]:
        del uuid
        return self.definition_answer

    def outcome_pages(
        self, uuid: UUIDType | str, configuration_index: int | None = None
    ) -> Iterator[list[OutcomeAnswer]]:
        del uuid
        for page in self.pages:
            self.page_requests.append(-1 if configuration_index is None else configuration_index)
            yield [
                outcome
                for outcome in page
                if configuration_index is None
                or outcome["configuration_index"] == configuration_index
            ]
        if self.page_error is not None:
            raise self.page_error


def _zip(client: PackageClient) -> tuple[bytes, zipfile.ZipFile]:
    content = b"".join(open_package(client, UUID))
    return content, zipfile.ZipFile(io.BytesIO(content))


def test_package_has_expected_order_and_exact_csv_text() -> None:
    definition = _definition(_STUDY_YAMLS[0])
    config = StudyConfiguration.from_mapping(yaml.safe_load(study_yaml(definition)))
    digest = StudyDefinition(
        config, Money(DEFAULT_INITIAL_WEALTH, Currency.EUR)
    ).definition_hash
    client = PackageClient(
        definition,
        [
            _configuration(0, {"equity_allocation": "0.4"}, 1),
            _configuration(
                1,
                {"withdrawal_rate": "0.04", "horizon_years": 30},
                1,
                successes=0,
            ),
        ],
        [[_outcome(0, 0), _outcome(1, 1, success=False)]],
    )
    client.run_answer["definition_hash"] = digest

    _, archive = _zip(client)

    assert archive.namelist() == [
        "study.yaml",
        "summary.csv",
        "outcomes.csv",
        "manifest.json",
    ]
    assert archive.read("summary.csv").decode() == (
        "configuration_index,equity_allocation,withdrawal_rate,horizon_years,"
        "simulations,successes,success_rate,lowest_final_wealth,median_final_wealth,"
        "highest_final_wealth,currency\n"
        "0,0.4,,,1,1,1.0,0,500000,1000000,EUR\n"
        "1,,0.04,30,1,0,0.0,0,500000,1000000,EUR\n"
    )
    assert archive.read("outcomes.csv").decode() == (
        "configuration_index,equity_allocation,withdrawal_rate,horizon_years,"
        "cohort_index,cohort_date,success,failure_month,failure_state,final_wealth,"
        "max_drawdown,months_simulated\n"
        "0,0.4,,,0,2000-01-01,true,,,100000,0.25,360\n"
        "1,,0.04,30,1,2001-01-01,false,12,depleted,100001,0.25,360\n"
    )


def test_manifest_fields_and_file_digests_match_zip_contents() -> None:
    definition = _definition(_STUDY_YAMLS[0])
    config = StudyConfiguration.from_mapping(yaml.safe_load(study_yaml(definition)))
    digest = StudyDefinition(
        config, Money(DEFAULT_INITIAL_WEALTH, Currency.EUR)
    ).definition_hash
    client = PackageClient(
        definition,
        [_configuration(0, {"equity_allocation": "0.4"}, 1)],
        [[_outcome(0, 0)]],
    )
    client.run_answer["definition_hash"] = digest
    _, archive = _zip(client)
    manifest = json.loads(archive.read("manifest.json"))

    assert manifest == {
        "format_version": 1,
        "run": {
            "uuid": UUID,
            "study_name": "Test study",
            "created_at": "2026-12-29T10:00:00+00:00",
            "started_at": None,
            "finished_at": None,
        },
        "definition_hash": digest,
        "data_hash": "e" * 64,
        "core_version": "0.1.0.dev0",
        "ui_version": ui_version,
        "initial_wealth": definition["initial_wealth"],
        "study_repeats_run": True,
        "study_note": None,
        "files": {
            name: {
                "sha256": hashlib.sha256(archive.read(name)).hexdigest(),
                "bytes": len(archive.read(name)),
                **({"rows": 1} if name.endswith(".csv") else {}),
            }
            for name in ("study.yaml", "summary.csv", "outcomes.csv")
        },
    }


def test_study_yaml_can_be_parsed_and_submitted_to_repeat_run(
    client: TestClient, service: FakeService
) -> None:
    definition = _definition(_STUDY_YAMLS[0])
    config = StudyConfiguration.from_mapping(yaml.safe_load(study_yaml(definition)))
    core_definition = StudyDefinition(
        config, Money(DEFAULT_INITIAL_WEALTH, Currency.EUR)
    )
    text = core_definition.to_text()
    run = run_answer(
        state="completed",
        definition_hash=core_definition.definition_hash,
        units=1,
    )
    service.answer("GET", f"/runs/{UUID}", run)
    service.answer(
        "GET",
        f"/runs/{UUID}/results",
        {
            "complete": True,
            "configurations": [
                _configuration(0, {"equity_allocation": "0.4"}, 1)
                | {"mean_final_wealth": "100000", "worst_drawdown": 0.2, "mean_max_drawdown": 0.1}
            ],
        },
    )
    service.answer("GET", f"/runs/{UUID}/definition", json.loads(text))
    service.answer(
        "GET",
        f"/runs/{UUID}/outcomes",
        {"complete": True, "outcomes": [_outcome(0, 0)], "next": None},
    )
    package = client.get(f"/api/v1/runs/{UUID}/package")
    with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
        exported_yaml = archive.read("study.yaml").decode()

    parsed = client.post("/api/v1/study/parse-text", json={"yaml_content": exported_yaml})
    assert parsed.status_code == 200
    service.answer("POST", "/runs", run_answer())
    submitted = client.post("/api/v1/runs", json=parsed.json())

    assert submitted.status_code == 201
    assert hashlib.sha256(service.requests[-1].body).hexdigest() == core_definition.definition_hash


def test_different_initial_capital_includes_definition_json() -> None:
    definition = _definition(_STUDY_YAMLS[0], amount="2500000")
    serialized = json.dumps(definition, sort_keys=True, indent=2).encode()
    client = PackageClient(
        definition,
        [_configuration(0, {"equity_allocation": "0.4"}, 0)],
    )
    client.run_answer["definition_hash"] = hashlib.sha256(serialized).hexdigest()
    _, archive = _zip(client)
    manifest = json.loads(archive.read("manifest.json"))

    assert manifest["study_repeats_run"] is False
    assert manifest["study_note"] == (
        "The initial capital of this run is 2500000 EUR, "
        "and the UI runs a study with 1000000 EUR. To repeat the run: "
        "fbf run --initial-capital 2500000 study.yaml"
    )
    assert archive.read("definition.json") == serialized
    assert manifest["files"]["definition.json"]["sha256"] == hashlib.sha256(serialized).hexdigest()


@pytest.mark.parametrize("amount", ["1000000", "2500000"])
def test_a_setting_that_the_yaml_loses_is_said(amount: str) -> None:
    definition = _definition(_STUDY_YAMLS[4], amount=amount)
    # Core reads these rates, but the YAML of a study with experiments cannot give them.
    definition["config"]["withdrawal_policy_values"] = ["0.03"]
    serialized = json.dumps(definition, sort_keys=True, indent=2).encode()
    client = PackageClient(definition, [_configuration(0, {}, 0)])
    client.run_answer["definition_hash"] = hashlib.sha256(serialized).hexdigest()
    _, archive = _zip(client)
    manifest = json.loads(archive.read("manifest.json"))

    assert manifest["study_repeats_run"] is False
    assert manifest["study_note"] == "study.yaml cannot express every setting of this study."
    assert archive.read("definition.json") == serialized


def test_core_unreadable_definition_omits_study_yaml() -> None:
    definition = _definition(_STUDY_YAMLS[0])
    definition["config"]["allocation_policy_type"] = "INVALID"
    client = PackageClient(definition, [])

    _, archive = _zip(client)
    manifest = json.loads(archive.read("manifest.json"))

    assert archive.namelist() == [
        "definition.json",
        "summary.csv",
        "outcomes.csv",
        "manifest.json",
    ]
    assert manifest["study_repeats_run"] is False
    assert "INVALID" in manifest["study_note"]


@pytest.mark.parametrize(
    "state", ["queued", "running", "paused", "failed", "cancelled"]
)
def test_incomplete_run_state_is_409_without_other_service_requests(
    state: str, client: TestClient, service: FakeService
) -> None:
    service.answer("GET", f"/runs/{UUID}", run_answer(state=state))

    response = client.get(f"/api/v1/runs/{UUID}/package")

    assert response.status_code == 409
    assert response.json()["detail"]["error"]["message"] == (
        f"Run {UUID} cannot be exported: it is {state}. Only a completed run can be."
    )
    assert [request.path for request in service.requests] == [f"/runs/{UUID}"]


@pytest.mark.parametrize(
    ("refused_path", "status", "message"),
    [
        (f"/runs/{UUID}", 404, "run not found"),
        (f"/runs/{UUID}/definition", 422, "definition refused"),
    ],
)
def test_service_refusal_is_returned_as_http_error_not_zip(
    refused_path: str,
    status: int,
    message: str,
    client: TestClient,
    service: FakeService,
) -> None:
    if refused_path.endswith("/definition"):
        service.answer("GET", f"/runs/{UUID}", run_answer(state="completed"))
        service.answer(
            "GET",
            f"/runs/{UUID}/results",
            {"complete": True, "configurations": []},
        )
    service.refuse("GET", refused_path, status, message)

    response = client.get(f"/api/v1/runs/{UUID}/package")

    assert response.status_code == status
    assert response.headers.get("content-type") != "application/zip"
    assert response.json()["detail"]["error"]["message"] == message


def test_outcome_pages_are_requested_only_as_stream_advances() -> None:
    definition = _definition(_STUDY_YAMLS[0])

    class MultiPageClient(PackageClient):
        def outcome_pages(
            self, uuid: UUIDType | str, configuration_index: int | None = None
        ) -> Iterator[list[OutcomeAnswer]]:
            del uuid
            for page_number in range(40):
                self.page_requests.append(
                    -1 if configuration_index is None else configuration_index
                )
                yield [
                    _outcome(
                        0 if configuration_index is None else configuration_index,
                        page_number * 2000 + index,
                    )
                    for index in range(2000)
                ]

    client = MultiPageClient(
        definition,
        [_configuration(0, {"equity_allocation": "0.4"}, 80_000)],
    )
    client.run_answer["definition_hash"] = StudyDefinition(
        StudyConfiguration.from_mapping(yaml.safe_load(study_yaml(definition))),
        Money(DEFAULT_INITIAL_WEALTH, Currency.EUR),
    ).definition_hash
    stream = open_package(client, UUID)

    assert client.page_requests == []
    for _chunk in stream:
        if client.page_requests:
            break
    assert client.page_requests == [-1]


def _memory_peak(pages: int) -> int:
    definition = _definition(_STUDY_YAMLS[0])

    class GeneratedPageClient(PackageClient):
        def outcome_pages(
            self, uuid: UUIDType | str, configuration_index: int | None = None
        ) -> Iterator[list[OutcomeAnswer]]:
            del uuid
            for page_number in range(pages):
                self.page_requests.append(
                    -1 if configuration_index is None else configuration_index
                )
                yield [
                    _outcome(0, page_number * 2000 + row)
                    for row in range(2000)
                ]

    generated = GeneratedPageClient(
        definition,
        [_configuration(0, {"equity_allocation": "0.4"}, pages * 2000)],
    )
    tracemalloc.start()
    tracemalloc.reset_peak()
    for _chunk in open_package(generated, UUID):
        pass
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return peak


def test_stream_memory_does_not_scale_with_number_of_outcome_pages() -> None:
    ten_page_peak = _memory_peak(10)
    forty_page_peak = _memory_peak(40)

    assert forty_page_peak < ten_page_peak * 1.5


@pytest.mark.parametrize("failure", ["second_page", "wrong_count"])
def test_page_errors_and_wrong_outcome_counts_never_finish_zip(
    failure: str,
) -> None:
    definition = _definition(_STUDY_YAMLS[0])
    pages = [[_outcome(0, 0)]]
    page_error = RuntimeError("second page unavailable") if failure == "second_page" else None
    client = PackageClient(
        definition,
        [_configuration(0, {"equity_allocation": "0.4"}, 2)],
        pages,
        page_error=page_error,
    )
    stream = open_package(client, UUID)
    partial: list[bytes] = []

    with pytest.raises(RuntimeError, match=r"second page|1 arrived"):
        for chunk in stream:
            partial.append(chunk)

    with pytest.raises(zipfile.BadZipFile):
        zipfile.ZipFile(io.BytesIO(b"".join(partial)))


def test_browser_sees_that_a_download_was_cut(service: FakeService) -> None:
    """Over a real server, because the test client raises the error of the application."""
    definition = _definition(_STUDY_YAMLS[0])
    service.answer("GET", f"/runs/{UUID}", run_answer(state="completed"))
    results = {"complete": True, "configurations": [_configuration(0, {"a": "1"}, 2)]}
    service.answer("GET", f"/runs/{UUID}/results", results)
    service.answer("GET", f"/runs/{UUID}/definition", definition)
    page = {"complete": True, "outcomes": [_outcome(0, 0)], "next": "0,0"}
    service.answer("GET", f"/runs/{UUID}/outcomes", page)
    service.refuse("GET", f"/runs/{UUID}/outcomes", 503, "The database does not answer.")
    server = uvicorn.Server(
        uvicorn.Config(create_app(Settings(service.url)), port=0, log_level="critical")
    )
    with socket.create_server(("127.0.0.1", 0)) as listener:
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        connection = http.client.HTTPConnection("127.0.0.1", listener.getsockname()[1], timeout=30)
        try:
            connection.request("GET", f"/api/v1/runs/{UUID}/package")
            response = connection.getresponse()
            assert response.status == 200
            with pytest.raises(http.client.IncompleteRead):
                response.read()
        finally:
            connection.close()
            server.should_exit = True
            thread.join(timeout=10)
