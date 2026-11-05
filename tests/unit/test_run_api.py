"""Unit tests for simulation execution API endpoints."""

from __future__ import annotations

import threading
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from fbf.ui.main import create_app
from fbf.ui.orchestration.execution_service import ExecutionService, ExecutionStatus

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


def _mock_built_study(total_units: int = 5) -> Any:
    """Create a mock BuiltStudy."""
    built = MagicMock()
    built.plan = MagicMock()
    built.plan.units = [MagicMock() for _ in range(total_units)]
    return built


def _mock_result(total_units: int = 5) -> Any:
    """Create a mock ResearchExecutionResult."""
    result = MagicMock()
    result.plan = MagicMock()
    result.plan.units = [MagicMock() for _ in range(total_units)]
    result.experiment_result = MagicMock()
    result.experiment_result.simulation_results = [
        MagicMock() for _ in range(total_units)
    ]
    return result


def _make_mock_slice(result: Any, start_index: int = 0) -> Any:
    """Create a mock ExecutionSlice wrapping a result."""
    chunk = MagicMock()
    chunk.start_index = start_index
    chunk.result = result
    return chunk


def _iter_result(total_units: int = 5) -> Any:
    """Return a side effect yielding one mock execution slice."""

    def _factory(*args: Any, **kwargs: Any) -> Any:
        return iter([_make_mock_slice(_mock_result(total_units))])

    return _factory


@pytest.fixture
def client() -> Generator[TestClient]:
    """Provide a TestClient with a fresh ExecutionService and no lifespan shutdown."""
    fresh_service = ExecutionService(max_workers=2)
    with (
        patch("fbf.ui.api.run._service", fresh_service),
        patch("fbf.ui.main._execution_service", fresh_service),
    ):
        app = create_app()
        with TestClient(app) as test_client:
            yield test_client
    fresh_service.shutdown(wait=True)


def test_execute_valid_yaml(client: TestClient) -> None:
    """POST /api/v1/run/execute with valid YAML returns 201 with QUEUED status."""
    with (
        patch(
            "fbf.ui.orchestration.execution_service.build_study_plan",
            return_value=_mock_built_study(5),
        ),
        patch(
            "fbf.ui.orchestration.execution_service.iter_execute_study_plan",
            side_effect=_iter_result(5),
        ),
    ):
        response = client.post(
            "/api/v1/run/execute",
            json={"yaml_content": VALID_STUDY_YAML, "data_dir": "."},
        )

    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "QUEUED"
    assert data["job_id"]
    assert data["total_units"] == 5
    assert data["units_completed"] == 0


def test_execute_empty_yaml(client: TestClient) -> None:
    """POST /api/v1/run/execute with empty YAML returns 400."""
    response = client.post(
        "/api/v1/run/execute",
        json={"yaml_content": "   ", "data_dir": "."},
    )
    assert response.status_code == 400
    data = response.json()
    assert data["detail"]["error"]["code"] == "EMPTY_CONTENT"


def test_execute_malformed_yaml(client: TestClient) -> None:
    """POST /api/v1/run/execute with malformed YAML returns 400."""
    response = client.post(
        "/api/v1/run/execute",
        json={"yaml_content": MALFORMED_YAML, "data_dir": "."},
    )
    assert response.status_code == 400
    data = response.json()
    assert data["detail"]["error"]["code"] in ("INVALID_YAML", "INVALID_SCHEMA")


def test_execute_invalid_schema(client: TestClient) -> None:
    """POST /api/v1/run/execute with missing schema fields returns 400."""
    response = client.post(
        "/api/v1/run/execute",
        json={"yaml_content": INVALID_SCHEMA_YAML, "data_dir": "."},
    )
    assert response.status_code == 400
    data = response.json()
    assert data["detail"]["error"]["code"] == "INVALID_SCHEMA"


def test_status_found(client: TestClient) -> None:
    """GET /api/v1/run/status/{job_id} returns 200 with job state."""
    with (
        patch(
            "fbf.ui.orchestration.execution_service.build_study_plan",
            return_value=_mock_built_study(3),
        ),
        patch(
            "fbf.ui.orchestration.execution_service.iter_execute_study_plan",
            side_effect=_iter_result(3),
        ),
    ):
        exec_resp = client.post(
            "/api/v1/run/execute",
            json={"yaml_content": VALID_STUDY_YAML, "data_dir": "."},
        )
        assert exec_resp.status_code == 201
        job_id = exec_resp.json()["job_id"]

        time.sleep(0.3)

        response = client.get(f"/api/v1/run/status/{job_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["job_id"] == job_id
        assert data["status"] in {s.value for s in ExecutionStatus}


def test_status_not_found(client: TestClient) -> None:
    """GET /api/v1/run/status/{job_id} returns 404 for unknown job."""
    response = client.get("/api/v1/run/status/nonexistent")
    assert response.status_code == 404
    data = response.json()
    assert data["detail"]["error"]["code"] == "JOB_NOT_FOUND"


def test_cancel_found(client: TestClient) -> None:
    """POST /api/v1/run/cancel/{job_id} cancels a RUNNING job."""
    worker_started = threading.Event()
    worker_block = threading.Event()

    def blocking_execute(*args: Any, **kwargs: Any) -> Any:
        worker_started.set()
        worker_block.wait(timeout=5.0)
        return iter([_make_mock_slice(_mock_result(1))])

    with (
        patch(
            "fbf.ui.orchestration.execution_service.build_study_plan",
            return_value=_mock_built_study(1),
        ),
        patch(
            "fbf.ui.orchestration.execution_service.iter_execute_study_plan",
            side_effect=blocking_execute,
        ),
    ):
        exec_resp = client.post(
            "/api/v1/run/execute",
            json={"yaml_content": VALID_STUDY_YAML, "data_dir": "."},
        )
        assert exec_resp.status_code == 201
        job_id = exec_resp.json()["job_id"]

        worker_started.wait(timeout=2.0)
        time.sleep(0.05)

        response = client.post(f"/api/v1/run/cancel/{job_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == ExecutionStatus.CANCELLING.value

        worker_block.set()
        time.sleep(0.3)


def test_cancel_not_found(client: TestClient) -> None:
    """POST /api/v1/run/cancel/{job_id} returns 404 for unknown job."""
    response = client.post("/api/v1/run/cancel/nonexistent")
    assert response.status_code == 404
    data = response.json()
    assert data["detail"]["error"]["code"] == "JOB_NOT_FOUND"


def test_cancel_terminal_state(client: TestClient) -> None:
    """POST /api/v1/run/cancel/{job_id} returns 409 for completed job."""
    with (
        patch(
            "fbf.ui.orchestration.execution_service.build_study_plan",
            return_value=_mock_built_study(1),
        ),
        patch(
            "fbf.ui.orchestration.execution_service.iter_execute_study_plan",
            side_effect=_iter_result(1),
        ),
    ):
        exec_resp = client.post(
            "/api/v1/run/execute",
            json={"yaml_content": VALID_STUDY_YAML, "data_dir": "."},
        )
        job_id = exec_resp.json()["job_id"]
        time.sleep(0.3)

        response = client.post(f"/api/v1/run/cancel/{job_id}")
        assert response.status_code == 409
        data = response.json()
        assert data["detail"]["error"]["code"] == "INVALID_STATE"


def test_execute_then_status_flow(client: TestClient) -> None:
    """Full lifecycle: execute -> poll -> completed."""
    with (
        patch(
            "fbf.ui.orchestration.execution_service.build_study_plan",
            return_value=_mock_built_study(3),
        ),
        patch(
            "fbf.ui.orchestration.execution_service.iter_execute_study_plan",
            side_effect=_iter_result(3),
        ),
    ):
        exec_resp = client.post(
            "/api/v1/run/execute",
            json={"yaml_content": VALID_STUDY_YAML, "data_dir": "."},
        )
        assert exec_resp.status_code == 201
        job_id = exec_resp.json()["job_id"]
        assert exec_resp.json()["status"] == "QUEUED"

        for _ in range(20):
            time.sleep(0.1)
            status_resp = client.get(f"/api/v1/run/status/{job_id}")
            assert status_resp.status_code == 200
            if status_resp.json()["status"] == "COMPLETED":
                break

        final = client.get(f"/api/v1/run/status/{job_id}").json()
        assert final["status"] == "COMPLETED"


# ------------------------------------------------------------------
# execute-config endpoint
# ------------------------------------------------------------------

VALID_STUDY_CONFIG_DTO = {
    "name": "Test Study",
    "description": "Test",
    "version": "1.0",
    "data_dir": ".",
    "allocation_policy_type": "ConstantAllocationPolicy",
    "allocation_policy_values": [0.60, 0.80],
    "withdrawal_policy_type": "FixedRealWithdrawalPolicy",
    "withdrawal_policy_values": [0.04],
    "horizon_years": [30],
}


def test_execute_config_valid_dto(client: TestClient) -> None:
    """POST /api/v1/run/execute-config with valid DTO returns 201."""
    with (
        patch(
            "fbf.ui.api.run._study_service",
        ) as mock_study_svc,
        patch(
            "fbf.ui.api.run.StudyConfiguration",
        ) as mock_config_cls,
        patch(
            "fbf.ui.api.run.build_study_plan",
            return_value=_mock_built_study(5),
        ),
        patch(
            "fbf.ui.orchestration.execution_service.iter_execute_study_plan",
            side_effect=_iter_result(5),
        ),
    ):
        mock_study_svc.resolve_data_dir.return_value = Path.cwd()
        mock_study_svc.config_dto_to_canonical_dict.return_value = {"metadata": {}}
        mock_config_cls.from_yaml.return_value = MagicMock()

        response = client.post(
            "/api/v1/run/execute-config",
            json=VALID_STUDY_CONFIG_DTO,
        )

    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "QUEUED"
    assert data["job_id"]
    assert data["total_units"] == 5


def test_execute_config_build_failure(client: TestClient) -> None:
    """POST /api/v1/run/execute-config returns 400 when plan build fails."""

    def failing_build(*args: Any, **kwargs: Any) -> Any:
        raise ValueError("Missing required policy field: cohorts")

    with (
        patch(
            "fbf.ui.api.run._study_service",
        ) as mock_study_svc,
        patch(
            "fbf.ui.api.run.StudyConfiguration",
        ) as mock_config_cls,
        patch(
            "fbf.ui.api.run.build_study_plan",
            side_effect=failing_build,
        ),
    ):
        mock_study_svc.resolve_data_dir.return_value = Path.cwd()
        mock_study_svc.config_dto_to_canonical_dict.return_value = {"metadata": {}}
        mock_config_cls.from_yaml.return_value = MagicMock()

        response = client.post(
            "/api/v1/run/execute-config",
            json=VALID_STUDY_CONFIG_DTO,
        )

    assert response.status_code == 400
    data = response.json()
    assert data["detail"]["error"]["code"] == "INVALID_SCHEMA"


def test_execute_config_then_status_flow(client: TestClient) -> None:
    """Full lifecycle via execute-config: submit -> poll -> completed."""
    with (
        patch(
            "fbf.ui.api.run._study_service",
        ) as mock_study_svc,
        patch(
            "fbf.ui.api.run.StudyConfiguration",
        ) as mock_config_cls,
        patch(
            "fbf.ui.api.run.build_study_plan",
            return_value=_mock_built_study(3),
        ),
        patch(
            "fbf.ui.orchestration.execution_service.iter_execute_study_plan",
            side_effect=_iter_result(3),
        ),
    ):
        mock_study_svc.resolve_data_dir.return_value = Path.cwd()
        mock_study_svc.config_dto_to_canonical_dict.return_value = {"metadata": {}}
        mock_config_cls.from_yaml.return_value = MagicMock()

        exec_resp = client.post(
            "/api/v1/run/execute-config",
            json=VALID_STUDY_CONFIG_DTO,
        )
        assert exec_resp.status_code == 201
        job_id = exec_resp.json()["job_id"]
        assert exec_resp.json()["status"] == "QUEUED"

        for _ in range(20):
            time.sleep(0.1)
            status_resp = client.get(f"/api/v1/run/status/{job_id}")
            assert status_resp.status_code == 200
            if status_resp.json()["status"] == "COMPLETED":
                break

        final = client.get(f"/api/v1/run/status/{job_id}").json()
        assert final["status"] == "COMPLETED"


# ------------------------------------------------------------------
# Dataset directory validation
# ------------------------------------------------------------------


def test_execute_requires_data_dir(client: TestClient) -> None:
    """POST /api/v1/run/execute rejects a missing operational data directory."""
    response = client.post("/api/v1/run/execute", json={"yaml_content": VALID_STUDY_YAML})

    assert response.status_code == 400
    assert response.json()["detail"]["error"]["code"] == "DATA_DIR_REQUIRED"


def test_execute_rejects_missing_data_directory(
    client: TestClient, tmp_path: Path
) -> None:
    from fbf.ui.orchestration.study_service import StudyService

    with patch(
        "fbf.ui.api.run._study_service", StudyService(workspace_root=tmp_path)
    ):
        response = client.post(
            "/api/v1/run/execute",
            json={"yaml_content": VALID_STUDY_YAML, "data_dir": "missing"},
        )

    assert response.status_code == 404
    assert response.json()["detail"]["error"]["code"] == "DATA_DIR_NOT_FOUND"


def test_execute_rejects_data_file(client: TestClient, tmp_path: Path) -> None:
    from fbf.ui.orchestration.study_service import StudyService

    data_file = tmp_path / "dataset.csv"
    data_file.write_text("date,value\n", encoding="utf-8")
    with patch(
        "fbf.ui.api.run._study_service", StudyService(workspace_root=tmp_path)
    ):
        response = client.post(
            "/api/v1/run/execute",
            json={"yaml_content": VALID_STUDY_YAML, "data_dir": "dataset.csv"},
        )

    assert response.status_code == 400
    assert response.json()["detail"]["error"]["code"] == "DATA_DIR_NOT_DIRECTORY"


def test_execute_rejects_data_dir_outside_workspace(
    client: TestClient, tmp_path: Path
) -> None:
    from fbf.ui.orchestration.study_service import StudyService

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    with patch(
        "fbf.ui.api.run._study_service", StudyService(workspace_root=workspace)
    ):
        response = client.post(
            "/api/v1/run/execute",
            json={"yaml_content": VALID_STUDY_YAML, "data_dir": str(outside)},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["error"]["code"] == "DATA_DIR_FORBIDDEN"


def test_execute_config_requires_data_dir(client: TestClient) -> None:
    """POST /api/v1/run/execute-config rejects a missing data directory."""
    payload = {key: value for key, value in VALID_STUDY_CONFIG_DTO.items() if key != "data_dir"}
    response = client.post("/api/v1/run/execute-config", json=payload)

    assert response.status_code == 400
    assert response.json()["detail"]["error"]["code"] == "DATA_DIR_REQUIRED"
