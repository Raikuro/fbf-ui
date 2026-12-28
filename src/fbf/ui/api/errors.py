"""Shared API error payloads and dataset-directory validation helpers."""

from __future__ import annotations

from fastapi import HTTPException, status
from pydantic import BaseModel

from fbf.ui.orchestration.study_service import (
    DataDirNotDirectoryError,
    DataDirNotFoundError,
    DataDirRequiredError,
    PathForbiddenError,
    StudyService,
)


class ErrorDetail(BaseModel):
    """Structured error payload."""

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Standardized API error response container."""

    error: ErrorDetail


_study_service = StudyService()


def http_error(status_code: int, code: str, message: str) -> HTTPException:
    """Construct standardized HTTPException with ErrorResponse detail payload."""
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
    )


def resolve_data_dir(
    data_dir: str | None,
    *,
    study_service: StudyService | None = None,
) -> str:
    """Resolve and validate an operational dataset directory for HTTP handlers."""
    service = study_service if study_service is not None else _study_service
    try:
        return str(service.resolve_data_dir(data_dir))
    except DataDirRequiredError:
        raise http_error(
            status.HTTP_400_BAD_REQUEST, "DATA_DIR_REQUIRED",
            "Dataset directory is required.",
        ) from None
    except PathForbiddenError:
        raise http_error(
            status.HTTP_403_FORBIDDEN, "DATA_DIR_FORBIDDEN",
            "Dataset directory is outside the permitted workspace.",
        ) from None
    except DataDirNotFoundError:
        raise http_error(
            status.HTTP_404_NOT_FOUND, "DATA_DIR_NOT_FOUND",
            "Dataset directory not found.",
        ) from None
    except DataDirNotDirectoryError:
        raise http_error(
            status.HTTP_400_BAD_REQUEST, "DATA_DIR_NOT_DIRECTORY",
            "Dataset path is not a directory.",
        ) from None
    except (OSError, ValueError):
        raise http_error(
            status.HTTP_400_BAD_REQUEST, "DATA_DIR_INVALID",
            "Dataset directory path is invalid.",
        ) from None
