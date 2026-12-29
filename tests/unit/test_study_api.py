"""Unit tests for YAML study loading, parsing, validation, and preview routes."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from support import FakeService

VALID_STUDY_YAML = """
metadata:
  name: Baseline Study
  description: Test backtest study configuration
  version: "1.0"
dataset:
  identifier: sp500_historical
allocation_policy:
  type: ConstantAllocationPolicy
  equity_allocation: [0.60, 0.80]
withdrawal_policy:
  type: FixedRealWithdrawalPolicy
  withdrawal_rate: [0.04]
cohorts:
  horizon_years: [30]
"""

MALFORMED_YAML = """
metadata: [invalid yaml structure : : :
"""

INVALID_SCHEMA_YAML = """
metadata:
  name: Incomplete Study
dataset:
  identifier: sp500_historical
"""


def _estimate(simulations: int = 4) -> dict[str, object]:
    return {
        "study_name": "Test Study",
        "simulations": simulations,
        "run_bytes": 1000,
        "batch_units": 2,
        "batch_bytes": 500,
        "batches": 2,
        "workers": 2,
    }


def test_parse_text_valid(client: TestClient) -> None:
    response = client.post(
        "/api/v1/study/parse-text",
        json={"yaml_content": VALID_STUDY_YAML},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Baseline Study"
    assert "dataset_identifier" not in data
    assert data["allocation_policy_type"] == "ConstantAllocationPolicy"
    assert data["allocation_policy_values"] == [0.6, 0.8]
    assert data["withdrawal_policy_values"] == [0.04]
    assert data["horizon_years"] == [30]
    assert data["source_yaml"] == VALID_STUDY_YAML


def test_parse_text_malformed(client: TestClient) -> None:
    response = client.post(
        "/api/v1/study/parse-text",
        json={"yaml_content": MALFORMED_YAML},
    )
    assert response.status_code == 400
    data = response.json()
    assert data["detail"]["error"]["code"] in ("INVALID_YAML", "INVALID_SCHEMA")


def test_parse_text_invalid_schema(client: TestClient) -> None:
    response = client.post(
        "/api/v1/study/parse-text",
        json={"yaml_content": INVALID_SCHEMA_YAML},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["error"]["code"] == "INVALID_SCHEMA"


def test_parse_text_empty(client: TestClient) -> None:
    response = client.post("/api/v1/study/parse-text", json={"yaml_content": "   "})
    assert response.status_code == 400
    assert response.json()["detail"]["error"]["code"] == "EMPTY_CONTENT"


def test_upload_valid_and_empty(client: TestClient) -> None:
    files = {
        "file": ("study.yaml", VALID_STUDY_YAML.encode("utf-8"), "application/x-yaml")
    }
    response = client.post("/api/v1/study/upload", files=files)
    assert response.status_code == 200
    assert response.json()["name"] == "Baseline Study"
    files = {"file": ("empty.yaml", b"", "application/x-yaml")}
    response = client.post("/api/v1/study/upload", files=files)
    assert response.status_code == 400
    assert response.json()["detail"]["error"]["code"] == "EMPTY_CONTENT"


def test_parse_path_valid_not_found_forbidden_directory(
    client: TestClient,
) -> None:
    test_file = Path.cwd() / "tests" / "fixtures" / "sample_study.yaml"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text(VALID_STUDY_YAML, encoding="utf-8")
    try:
        rel_path = str(test_file.relative_to(Path.cwd()))
        response = client.post("/api/v1/study/parse-path", json={"path": rel_path})
        assert response.status_code == 200
    finally:
        if test_file.exists():
            test_file.unlink()
    response = client.post(
        "/api/v1/study/parse-path", json={"path": "tests/fixtures/missing.yaml"}
    )
    assert response.json()["detail"]["error"]["code"] == "FILE_NOT_FOUND"
    response = client.post(
        "/api/v1/study/parse-path", json={"path": "../../etc/passwd"}
    )
    assert response.json()["detail"]["error"]["code"] == "PATH_FORBIDDEN"
    response = client.post("/api/v1/study/parse-path", json={"path": "tests"})
    assert response.json()["detail"]["error"]["code"] == "IS_DIRECTORY"


def test_validate_form_uses_service(
    client: TestClient, service: FakeService
) -> None:
    service.answer("POST", "/estimates", _estimate(10))
    response = client.post(
        "/api/v1/study/validate-form",
        json={
            "name": "Test Study",
            "allocation_policy_type": "ConstantAllocationPolicy",
            "allocation_policy_values": [0.6],
            "withdrawal_policy_type": "FixedRealWithdrawalPolicy",
            "withdrawal_policy_values": [0.04],
            "horizon_years": [30],
        },
    )
    assert response.status_code == 200
    assert response.json()["is_valid"] is True
    assert response.json()["unit_count"] == 10


def test_validate_form_reports_refused_edit(client: TestClient) -> None:
    with patch(
        "fbf.ui.api.study._service.config_dto_to_canonical_dict",
        side_effect=ValueError("allocation_policy_values cannot be edited"),
    ):
        response = client.post(
            "/api/v1/study/validate-form",
            json={
                "allocation_policy_type": "ConstantAllocationPolicy",
                "allocation_policy_values": [0.7],
                "withdrawal_policy_type": "FixedRealWithdrawalPolicy",
                "withdrawal_policy_values": [0.04],
                "horizon_years": [30],
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["is_valid"] is False
    assert any(
        "allocation_policy_values cannot be edited" in error
        for error in body["errors"]
    )


def test_export_yaml_returns_yaml_content(client: TestClient) -> None:
    response = client.post(
        "/api/v1/study/export",
        json={
            "name": "Exported Study",
            "allocation_policy_type": "ConstantAllocationPolicy",
            "allocation_policy_values": [0.6],
            "withdrawal_policy_type": "FixedRealWithdrawalPolicy",
            "withdrawal_policy_values": [0.04],
            "horizon_years": [30],
        },
    )
    assert response.status_code == 200
    assert "yaml_content" in response.json()
    assert "final_value_target:" not in response.json()["yaml_content"]


def test_export_yaml_returns_invalid_schema_error(client: TestClient) -> None:
    with patch(
        "fbf.ui.api.study._service.export_yaml",
        side_effect=ValueError("unsupported study settings"),
    ):
        response = client.post("/api/v1/study/export", json={})
    assert response.status_code == 400
    assert response.json()["detail"]["error"] == {
        "code": "INVALID_SCHEMA",
        "message": "unsupported study settings",
    }
