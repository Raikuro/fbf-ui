"""HTTP client for the fbf-api service."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator, Sequence
from decimal import Decimal
from http.client import HTTPException, HTTPResponse, IncompleteRead
from socket import gaierror
from typing import Any, TypedDict, cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener
from uuid import UUID

from fbf.ui.errors import RequestError

_TIMEOUT_SECONDS = 120
# Every page asks for the version, so a service that hangs must not hold them for long.
_VERSION_TIMEOUT_SECONDS = 5
# How many times to ask again for a CSV when the service is busy and says how long to wait.
_BUSY_ATTEMPTS = 60
_CHUNK_BYTES = 64 * 1024
_HOW_TO_START = """\
To start it, in the checkout of fbf-core:
  docker compose up -d --wait
  fbf-api work    # in one terminal
  fbf-api serve   # in another terminal
If it has another address, set api.url in fbf-ui.toml."""


class DefinitionAnswer(TypedDict):
    definition: str
    definition_hash: str
    study_name: str
    configurations: int
    study: dict[str, Any]


class RunStudyAnswer(TypedDict):
    study: dict[str, Any]
    initial_wealth: str


class EstimateAnswer(TypedDict):
    study_name: str
    simulations: int
    run_bytes: int
    batch_units: int
    batch_bytes: int
    batches: int
    workers: int


class MemoryAnswer(TypedDict):
    units: int
    run_bytes: int
    batch_units: int
    batch_bytes: int


class RunAnswer(TypedDict):
    uuid: str
    study_name: str
    definition_hash: str
    data_hash: str
    core_version: str
    state: str
    units: int
    batches_total: int
    batches_completed: int
    estimate: MemoryAnswer
    workers: int
    created_at: str
    started_at: str | None
    finished_at: str | None
    error: str | None


class RunPageAnswer(TypedDict):
    runs: list[RunAnswer]
    next: str | None


class ConfigurationAnswer(TypedDict):
    configuration_index: int
    parameters: dict[str, int | bool | str]
    simulations: int
    successes: int
    lowest_final_wealth: str | None
    median_final_wealth: str | None
    highest_final_wealth: str | None
    mean_final_wealth: str | None
    worst_drawdown: float | None
    mean_max_drawdown: float | None
    currency: str


class ResultsAnswer(TypedDict):
    complete: bool
    cohorts: int
    configurations: list[ConfigurationAnswer]


class HighestRateAnswer(TypedDict):
    parameters: dict[str, int | bool | str]
    withdrawal_rate: str | None
    next_rate: str | None
    configuration_index: int | None
    simulations: int
    successes: int | None


class HighestRatesAnswer(TypedDict):
    target: str
    rates: list[HighestRateAnswer]


class OutcomeFields(TypedDict):
    configuration_index: int
    cohort_index: int
    success: bool
    failure_month: int | None
    failure_state: str | None
    final_wealth: str
    max_drawdown: float | None
    months_simulated: int


class OutcomeAnswer(OutcomeFields):
    cohort_date: str


class OutcomePageAnswer(TypedDict):
    complete: bool
    outcomes: list[OutcomeAnswer]
    next: str | None


class MonthAnswer(TypedDict):
    date: str
    wealth: str
    withdrawal: str | None
    drawdown: float | None
    equity_weight: str | None
    loan: str | None
    net_worth: str | None


class CohortAnswer(TypedDict):
    cohort_index: int
    cohort_date: str
    outcome: OutcomeFields
    months: list[MonthAnswer]


class TrajectoriesAnswer(TypedDict):
    configuration_index: int
    first_cohort: int
    cohorts: list[CohortAnswer]


class ServiceError(RequestError):
    """The service did not answer, or refused the request."""


class _Busy(ServiceError):
    """The service refused the request for now, and said when to ask again."""

    def __init__(self, status: int, code: str, message: str, seconds: int) -> None:
        super().__init__(status, code, message)
        self.seconds = seconds


class ApiClient:
    """The routes of fbf-api that the UI uses."""

    def __init__(self, base_url: str) -> None:
        self._base_url = base_url.rstrip("/")
        self._opener = build_opener(ProxyHandler({}))

    def _not_the_service(self, url: str, status: int) -> ServiceError:
        return ServiceError(
            502,
            "not_the_service",
            f"{url} does not look like fbf-api (HTTP {status}).",
        )

    def _request(
        self,
        method: str,
        path: str,
        body: str | bytes | None = None,
        timeout: int = _TIMEOUT_SECONDS,
        content_type: str = "application/json",
    ) -> Any:
        try:
            with self._open(method, path, body, timeout, content_type) as response:
                status = response.status
                raw = response.read()
        except (HTTPException, OSError) as error:  # the request was already sent
            raise self._no_answer(method, path, error) from error
        if status == 204 and not raw:
            return None
        try:
            parsed = json.loads(raw)
        except ValueError as error:
            raise self._not_the_service(self._base_url, status) from error
        if not isinstance(parsed, dict):
            raise self._not_the_service(self._base_url, status)
        return parsed

    def _open(
        self,
        method: str,
        path: str,
        body: str | bytes | None = None,
        timeout: int = _TIMEOUT_SECONDS,
        content_type: str = "application/json",
    ) -> HTTPResponse:
        """Send a request, and return the answer before its body is read."""
        url = self._base_url + path
        data = body.encode() if isinstance(body, str) else body
        request = Request(url, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", content_type)
        try:
            response = self._opener.open(request, timeout=timeout)
        except HTTPError as error:
            try:
                raw_error = error.read()
                payload = json.loads(raw_error)
                detail = payload["error"]
                code = detail["code"]
                message = detail["message"]
                if not isinstance(code, str) or not isinstance(message, str):
                    raise TypeError
            except (HTTPException, OSError, ValueError, LookupError, TypeError) as parse_error:
                raise self._not_the_service(self._base_url, error.code) from parse_error
            wait = error.headers.get("Retry-After", "")
            if error.code == 503 and wait.isdecimal():
                raise _Busy(error.code, code, message, int(wait)) from error
            raise ServiceError(error.code, code, message) from error
        except (HTTPException, OSError) as error:
            raise self._no_answer(method, path, error) from error
        return cast(HTTPResponse, response)

    def _no_answer(self, method: str, path: str, error: Exception) -> ServiceError:
        """Return the error for a request that got no whole answer."""
        reason = error.reason if isinstance(error, URLError) else error
        message = f"fbf-api does not answer at {self._base_url}. {reason}\n{_HOW_TO_START}"
        never_connected = isinstance(reason, ConnectionRefusedError | gaierror)
        if (method, path) == ("POST", "/runs") and not never_connected:
            message += "\nThe run may exist."
        if method == "DELETE" and not never_connected:
            message += "\nThe run may have been deleted."
        return ServiceError(503, "service_unavailable", message)

    def _open_when_free(self, path: str) -> HTTPResponse:
        """Ask again while the service says that it is busy, and how long to wait."""
        for _ in range(_BUSY_ATTEMPTS):
            try:
                return self._open("GET", path)
            except _Busy as busy:
                time.sleep(busy.seconds)
        return self._open("GET", path)

    def csv(self, uuid: UUID | str, data: str) -> Iterator[bytes]:
        """Yield in chunks the CSV of the ``summary`` or the ``outcomes`` of a completed run.

        Nothing is asked before the first chunk is. Raises ``ServiceError``, also after some
        chunks, if the file does not arrive whole.
        """
        path = f"/runs/{uuid}/{data}.csv"
        with self._open_when_free(path) as response:
            if response.headers.get_content_type() != "text/csv":
                raise self._not_the_service(self._base_url, response.status)
            try:
                while chunk := response.read(_CHUNK_BYTES):
                    yield chunk
                # A body with a length ends without an error when it is cut.
                if response.length:
                    raise IncompleteRead(b"", response.length)
            except (HTTPException, OSError) as error:
                raise self._no_answer("GET", path, error) from error

    def supervisor_running(self) -> bool | None:
        """Say whether something runs the studies of the service, or None if it does not say."""
        running = self._request("GET", "/health").get("supervisor_running")
        return running if isinstance(running, bool) else None

    def core_version(self) -> str:
        """Return the version of fbf-core of the service, which runs the studies."""
        health = self._request("GET", "/health", timeout=_VERSION_TIMEOUT_SECONDS)
        return str(health.get("core_version", "unknown"))

    def define(
        self, study: dict[str, Any], initial_wealth: str, *, search_rates: bool = False
    ) -> DefinitionAnswer:
        """Read a study mapping, as JSON holds it, and give its definition."""
        body = {"study": study, "initial_wealth": initial_wealth, "search_rates": search_rates}
        return cast(DefinitionAnswer, self._request("POST", "/definitions", json.dumps(body)))

    def send_file(self, content: bytes) -> str:
        """Upload one study data file and return its SHA-256."""
        answer = self._request(
            "POST", "/files", content, content_type="text/csv"
        )
        return cast(str, answer["sha256"])

    def file(self, sha256: str) -> bytes:
        """Return the contents of a study data file stored by its SHA-256."""
        path = f"/files/{sha256}"
        with self._open("GET", path) as response:
            if response.headers.get_content_type() != "text/csv":
                raise self._not_the_service(self._base_url, response.status)
            try:
                return response.read()
            except (HTTPException, OSError) as error:
                raise self._no_answer("GET", path, error) from error

    def study(self, uuid: UUID | str) -> RunStudyAnswer:
        return cast(RunStudyAnswer, self._request("GET", f"/runs/{uuid}/study"))

    def create_run(self, text: str) -> RunAnswer:
        return cast(RunAnswer, self._request("POST", "/runs", text))

    def estimate(self, text: str) -> EstimateAnswer:
        return cast(EstimateAnswer, self._request("POST", "/estimates", text))

    def run(self, uuid: UUID | str) -> RunAnswer:
        return cast(RunAnswer, self._request("GET", f"/runs/{uuid}"))

    def runs(
        self, state: str | None = None, before: str | None = None
    ) -> RunPageAnswer:
        query: dict[str, str | int] = {"limit": 50}
        if state is not None:
            query["state"] = state
        if before is not None:
            query["before"] = before
        return cast(RunPageAnswer, self._request("GET", f"/runs?{urlencode(query)}"))

    def cancel(self, uuid: UUID | str) -> RunAnswer:
        return cast(RunAnswer, self._request("POST", f"/runs/{uuid}/cancel"))

    def delete(self, uuid: UUID | str) -> None:
        self._request("DELETE", f"/runs/{uuid}")

    def pause(self, uuid: UUID | str) -> RunAnswer:
        return cast(RunAnswer, self._request("POST", f"/runs/{uuid}/pause"))

    def resume(self, uuid: UUID | str) -> RunAnswer:
        return cast(RunAnswer, self._request("POST", f"/runs/{uuid}/resume"))

    def results(
        self, uuid: UUID | str, start: Sequence[str] = ()
    ) -> ResultsAnswer:
        path = f"/runs/{uuid}/results"
        if start:
            query = urlencode([("start", condition) for condition in start])
            path += f"?{query}"
        return cast(ResultsAnswer, self._request("GET", path))

    def highest_rates(self, uuid: UUID | str, target: Decimal) -> HighestRatesAnswer:
        path = f"/runs/{uuid}/highest-rates?{urlencode({'target': target})}"
        return cast(HighestRatesAnswer, self._request("GET", path))

    def definition(self, uuid: UUID | str) -> dict[str, Any]:
        return cast(
            dict[str, Any], self._request("GET", f"/runs/{uuid}/definition")
        )

    def outcome_pages(
        self, uuid: UUID | str, configuration_index: int | None = None
    ) -> Iterator[list[OutcomeAnswer]]:
        query: dict[str, str | int] = {
            "limit": 10_000,
        }
        if configuration_index is not None:
            query["configuration_index"] = configuration_index
        while True:
            page = cast(
                OutcomePageAnswer,
                self._request(
                    "GET", f"/runs/{uuid}/outcomes?{urlencode(query)}"
                ),
            )
            if not page["complete"]:
                raise ServiceError(
                    409, "RESULT_NOT_READY", f"Run {uuid} is not completed."
                )
            yield page["outcomes"]
            if page["next"] is None:
                return
            query["after"] = page["next"]

    def outcomes(
        self, uuid: UUID | str, configuration_index: int
    ) -> list[OutcomeAnswer]:
        return [
            outcome
            for page in self.outcome_pages(uuid, configuration_index)
            for outcome in page
        ]

    def trajectory(
        self, uuid: UUID | str, configuration_index: int, cohort_index: int
    ) -> CohortAnswer:
        query = urlencode(
            {
                "configuration_index": configuration_index,
                "first_cohort": cohort_index,
                "cohorts": 1,
            }
        )
        answer = cast(
            TrajectoriesAnswer,
            self._request("GET", f"/runs/{uuid}/trajectories?{query}"),
        )
        return answer["cohorts"][0]
