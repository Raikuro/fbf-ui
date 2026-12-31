"""HTTP client for the fbf-api service."""

from __future__ import annotations

import json
from collections.abc import Iterator
from decimal import Decimal
from http.client import HTTPException
from socket import gaierror
from typing import Any, TypedDict, cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener
from uuid import UUID

from fbf.ui.errors import RequestError

_TIMEOUT_SECONDS = 120
_HOW_TO_START = """\
To start it, in the checkout of fbf-api:
  fbf-api work    # in one terminal
  fbf-api serve   # in another terminal
If it has another address, set api.url in fbf-ui.toml."""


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

    def _request(self, method: str, path: str, definition_text: str | None = None) -> Any:
        url = self._base_url + path
        body = None if definition_text is None else definition_text.encode()
        request = Request(url, data=body, method=method)
        if body is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with self._opener.open(request, timeout=_TIMEOUT_SECONDS) as response:
                status = response.status
                raw = response.read()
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
            raise ServiceError(error.code, code, message) from error
        except (HTTPException, OSError) as error:
            reason = error.reason if isinstance(error, URLError) else error
            message = f"fbf-api does not answer at {self._base_url}. {reason}\n{_HOW_TO_START}"
            never_connected = isinstance(reason, ConnectionRefusedError | gaierror)
            if (method, path) == ("POST", "/runs") and not never_connected:
                message += "\nThe run may exist."
            if method == "DELETE" and not never_connected:
                message += "\nThe run may have been deleted."
            raise ServiceError(503, "service_unavailable", message) from error
        if status == 204 and not raw:
            return None
        try:
            parsed = json.loads(raw)
        except ValueError as error:
            raise self._not_the_service(self._base_url, status) from error
        if not isinstance(parsed, dict):
            raise self._not_the_service(self._base_url, status)
        return parsed

    def supervisor_running(self) -> bool | None:
        """Say whether something runs the studies of the service, or None if it does not say."""
        running = self._request("GET", "/health").get("supervisor_running")
        return running if isinstance(running, bool) else None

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

    def results(self, uuid: UUID | str) -> ResultsAnswer:
        return cast(ResultsAnswer, self._request("GET", f"/runs/{uuid}/results"))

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
