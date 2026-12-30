"""FastAPI application entrypoint for fbf-ui."""

from __future__ import annotations

import math
import sys
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from fbf.ui import __version__
from fbf.ui.api import api_v1_router
from fbf.ui.api.local_only import refuse_foreign_requests
from fbf.ui.errors import RequestError
from fbf.ui.orchestration.api_client import ApiClient
from fbf.ui.presentation import presentation_router
from fbf.ui.settings import Settings, load_settings

STATIC_DIR = Path(__file__).resolve().parent / "presentation" / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the FastAPI web application."""
    resolved = load_settings() if settings is None else settings
    app = FastAPI(
        title="FBF UI — FIRE Backtesting Framework",
        description="Web Interface, Application Orchestration, and Visualization for FBF.",
        version=__version__,
    )
    app.state.api = ApiClient(resolved.api_url)
    app.middleware("http")(refuse_foreign_requests)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        del request

        def finite_json(value: object) -> object:
            if isinstance(value, float) and not math.isfinite(value):
                return str(value)
            if isinstance(value, dict):
                return {key: finite_json(item) for key, item in value.items()}
            if isinstance(value, list):
                return [finite_json(item) for item in value]
            return value

        return JSONResponse(
            status_code=422,
            content={"detail": finite_json(jsonable_encoder(exc.errors()))},
        )

    @app.exception_handler(RequestError)
    async def request_error_handler(
        request: Request, exc: RequestError
    ) -> JSONResponse:
        del request
        return JSONResponse(
            status_code=exc.status,
            content={
                "detail": {
                    "error": {"code": exc.code, "message": exc.message}
                }
            },
        )

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    app.include_router(api_v1_router)
    app.include_router(presentation_router)

    return app


app = create_app()


def main() -> None:
    """CLI launcher for fbf-ui web server."""
    try:
        import uvicorn
    except ImportError:
        print(
            "Error: uvicorn is required to run the fbf-ui web server.",
            file=sys.stderr,
        )
        sys.exit(1)

    print(f"Starting FBF UI server v{__version__} on http://127.0.0.1:8000")
    uvicorn.run("fbf.ui.main:app", host="127.0.0.1", port=8000, reload=True)


if __name__ == "__main__":
    main()
