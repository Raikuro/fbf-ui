"""Refuse the requests that do not come from this computer (D013)."""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import Request, status
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost"})
_READING_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _is_local(url: str) -> bool:
    try:
        parts = urlsplit(url)
        _ = parts.port  # an invalid port raises ValueError
    except ValueError:
        return False
    return "@" not in parts.netloc and parts.hostname in _LOCAL_HOSTS


def _refusal(code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN,
        content={"detail": {"error": {"code": code, "message": message}}},
    )


class LocalOnlyMiddleware:
    """Refuse a foreign Host, and a change that a foreign Origin asks for.

    It is not a ``BaseHTTPMiddleware``, which ends a response as if it were whole when an error
    cuts it: a package of results would look complete.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        refusal = _check(Request(scope)) if scope["type"] == "http" else None
        await (refusal or self.app)(scope, receive, send)


def _check(request: Request) -> JSONResponse | None:
    if not _is_local(f"//{request.headers.get('host', '')}"):
        return _refusal("FORBIDDEN_HOST", "The Host is not local.")
    origin = request.headers.get("origin")
    if request.method not in _READING_METHODS and origin is not None and not _is_local(origin):
        return _refusal("FORBIDDEN_ORIGIN", "The Origin is not local.")
    return None
