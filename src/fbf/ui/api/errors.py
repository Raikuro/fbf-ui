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
    except DataDirRequiredError as err:
        raise http_error(
            status.HTTP_400_BAD_REQUEST, "DATA_DIR_REQUIRED", str(err)
        ) from None
    except PathForbiddenError as err:
        raise http_error(
            status.HTTP_403_FORBIDDEN, "DATA_DIR_FORBIDDEN", str(err)
        ) from None
    except DataDirNotFoundError as err:
        raise http_error(
            status.HTTP_404_NOT_FOUND, "DATA_DIR_NOT_FOUND", str(err)
        ) from None
    except DataDirNotDirectoryError as err:
        raise http_error(
            status.HTTP_400_BAD_REQUEST, "DATA_DIR_NOT_DIRECTORY", str(err)
        ) from None
