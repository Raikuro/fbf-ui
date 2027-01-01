"""A fake fbf-api over real HTTP."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qsl, urlsplit

UUID = "11111111-1111-4111-8111-111111111111"
CORE_VERSION = "9.8.7"


@dataclass(frozen=True)
class ReceivedRequest:
    method: str
    path: str
    query: dict[str, str]
    query_items: tuple[tuple[str, str], ...]
    headers: Message
    body: bytes


class Cut(bytes):
    """The first bytes of an answer that is not sent whole."""


class FakeService(ThreadingHTTPServer):
    """Give the answers of a test, and keep the requests received."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.url = f"http://127.0.0.1:{self.server_port}"
        self.requests: list[ReceivedRequest] = []
        self.headers: dict[str, str] = {}
        self.files: dict[str, bytes] = {}
        self.answers: dict[tuple[str, str], list[tuple[int, Any]]] = {}
        self.query_answers: dict[
            tuple[str, str, tuple[tuple[str, str], ...]],
            list[tuple[int, Any]],
        ] = {}

    def answer(self, method: str, path: str, body: Any, status: int = 200) -> None:
        """Add an answer to a route. The last one is repeated.

        The ``bytes`` of a ``.csv`` route are a CSV, and ``Cut`` ones are the start of a chunked
        body that never ends.
        """
        self.answers.setdefault((method, path), []).append((status, body))

    def answer_query(
        self,
        method: str,
        path: str,
        query: dict[str, str] | list[tuple[str, str]],
        body: Any,
        status: int = 200,
    ) -> None:
        """Add an answer to a route with a specific query. The last one is repeated."""
        items = query.items() if isinstance(query, dict) else query
        key = (method, path, tuple(sorted(items)))
        self.query_answers.setdefault(key, []).append((status, body))

    def read_studies(self, configurations: int = 1) -> None:
        """Answer ``POST /definitions`` with the study as it arrives, which Core would complete."""

        def read(body: bytes) -> dict[str, Any]:
            study = json.loads(body)["study"]
            metadata = {"name": "Unnamed Study", "description": "", "version": ""}
            # Core gives these three as texts.
            metadata |= {key: str(value) for key, value in study.get("metadata", {}).items()}
            return definition_answer(
                study | {"metadata": metadata}, body.decode(), configurations
            )

        self.answer("POST", "/definitions", read)

    def refuse(self, method: str, path: str, status: int, message: str) -> None:
        """Add an error in the envelope of the service."""
        self.answer(
            method,
            path,
            {"error": {"code": "some_code", "message": message}},
            status,
        )


class _Handler(BaseHTTPRequestHandler):
    server: FakeService

    def _serve(self) -> None:
        parts = urlsplit(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        route = (self.command, parts.path)
        if route == ("GET", "/health") and route not in self.server.answers:
            # Every page with a run also asks this, so it is not one of the requests of a test.
            self._send(200, {"supervisor_running": True, "core_version": CORE_VERSION})
            return
        query_items = tuple(parse_qsl(parts.query))
        query = dict(query_items)
        self.server.requests.append(
            ReceivedRequest(
                self.command,
                parts.path,
                query,
                query_items,
                self.headers,
                body,
            )
        )
        if route == ("POST", "/files") and route not in self.server.answers:
            digest = hashlib.sha256(body).hexdigest()
            self.server.files[digest] = body
            self._send(200, {"sha256": digest})
            return
        if self.command == "GET" and parts.path.startswith("/files/"):
            if route in self.server.answers:
                file_answers = self.server.answers[route]
            else:
                content = self.server.files.get(parts.path.removeprefix("/files/"))
                if content is None:
                    self._send(
                        404,
                        {"error": {"code": "file_not_found", "message": "file not found"}},
                    )
                else:
                    self._send(200, content)
                return
            status, answer = (
                file_answers.pop(0) if len(file_answers) > 1 else file_answers[0]
            )
            if callable(answer):
                answer = answer(body)
            if answer is not None or status == 204:
                self._send(status, answer)
            return
        query_key = (self.command, parts.path, tuple(sorted(query_items)))
        answers = self.server.query_answers.get(query_key)
        if answers is None:
            answers = self.server.answers[(self.command, parts.path)]
        status, answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if callable(answer):
            answer = answer(body)
        if answer is not None or status == 204:
            self._send(status, answer)

    def _send(self, status: int, answer: Any) -> None:
        if answer is None:
            raw = b""
        elif isinstance(answer, bytes):
            raw = answer
        else:
            raw = json.dumps(answer).encode()
        chunked = isinstance(answer, Cut)
        if chunked:
            self.protocol_version = "HTTP/1.1"  # chunks do not exist in 1.0
            self.close_connection = True
        self.send_response(status)
        path = urlsplit(self.path).path
        if (
            path.endswith(".csv") or (self.command == "GET" and path.startswith("/files/"))
        ) and status == 200:
            self.send_header("Content-Type", "text/csv; charset=utf-8")
        if chunked:
            self.send_header("Transfer-Encoding", "chunked")
            raw = f"{len(raw):x}\r\n".encode() + raw + b"\r\n"
        else:
            self.send_header("Content-Length", str(len(raw)))
        for name, value in self.server.headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = do_DELETE = _serve

    def log_message(self, format: str, *args: Any) -> None:
        pass


def definition_answer(
    study: dict[str, Any], definition: str, configurations: int = 1
) -> dict[str, Any]:
    """Return what ``POST /definitions`` answers."""
    return {
        "definition": definition,
        "definition_hash": hashlib.sha256(definition.encode()).hexdigest(),
        "study_name": study["metadata"]["name"],
        "configurations": configurations,
        "study": study,
    }


def run_answer(**changes: Any) -> dict[str, Any]:
    """Return the answer of a run that has just been created, with some changes."""
    return {
        "uuid": UUID,
        "study_name": "Test study",
        "definition_hash": "d" * 64,
        "data_hash": "e" * 64,
        "core_version": "0.1.0.dev0",
        "state": "queued",
        "units": 1739,
        "batches_total": 8,
        "batches_completed": 0,
        "estimate": {
            "units": 1739,
            "run_bytes": 300 * 2**20,
            "batch_units": 218,
            "batch_bytes": 200 * 2**20,
        },
        "workers": 4,
        "created_at": "2026-12-29T10:00:00+00:00",
        "started_at": None,
        "finished_at": None,
        "error": None,
    } | changes
