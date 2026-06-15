from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from cfd_server.models.visualization import (
    VisualizationResponse,
    VisualizeCfdResultsParams,
    VisualizeCfdResultsPayload,
)


def _error_response(message: str) -> VisualizationResponse:
    return VisualizationResponse(status="error", summary=message, artifact=None)


def _first_error_message(exc: ValidationError) -> str:
    issue = exc.errors()[0]
    return str(issue.get("msg", "Invalid input."))


def validate_visualize_cfd_results_inputs(
    payload: VisualizeCfdResultsPayload | Mapping[str, Any],
) -> tuple[VisualizeCfdResultsParams | None, VisualizationResponse | None]:
    data = payload.model_dump() if isinstance(payload, VisualizeCfdResultsPayload) else dict(payload)
    try:
        return VisualizeCfdResultsParams.model_validate(data), None
    except ValidationError as exc:
        return None, _error_response(_first_error_message(exc))


__all__ = ["validate_visualize_cfd_results_inputs"]
