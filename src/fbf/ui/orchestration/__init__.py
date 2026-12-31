"""Orchestration layer facade."""

from __future__ import annotations

from fbf.ui.orchestration.api_client import ApiClient, ServiceError
from fbf.ui.orchestration.optimization_service import (
    SwrCriterion,
    SwrCurvePointDTO,
    SwrCurveRequest,
    SwrCurveResultDTO,
    SwrSolutionDTO,
    submit_search,
)
from fbf.ui.orchestration.run_service import (
    CohortGridDataDTO,
    CohortGridDTO,
    ResultsConfigurationDTO,
    ResultsDTO,
    ResultStatisticsDTO,
    RunDTO,
    RunPageDTO,
    TrajectoryDTO,
)
from fbf.ui.orchestration.study_service import (
    StudyConfigDTO,
    StudyService,
    ValidationResultDTO,
)

__all__ = [
    "ApiClient",
    "CohortGridDTO",
    "CohortGridDataDTO",
    "ResultStatisticsDTO",
    "ResultsConfigurationDTO",
    "ResultsDTO",
    "RunDTO",
    "RunPageDTO",
    "ServiceError",
    "StudyConfigDTO",
    "StudyService",
    "SwrCriterion",
    "SwrCurvePointDTO",
    "SwrCurveRequest",
    "SwrCurveResultDTO",
    "SwrSolutionDTO",
    "TrajectoryDTO",
    "ValidationResultDTO",
    "submit_search",
]
