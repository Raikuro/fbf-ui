"""The error that the application answers with a status and a code."""

from __future__ import annotations


class RequestError(Exception):
    """A request that cannot be answered. ``main.py`` turns it into the JSON envelope."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
