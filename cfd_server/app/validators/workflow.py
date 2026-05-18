from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TypeVar

from pydantic import ValidationError

from cfd_server.core.validation import error
from cfd_server.models.workflow import (
    AirfoilGeometryPayload,
    AirfoilGeometryParams,
    AirfoilWorkflowPayload,
    AirfoilWorkflowParams,
    CheckSolverResultsPayload,
    CheckSolverResultsParams,
    GeometryMetadataModel,
    MeshGenerationPayload,
    MeshGenerationParams,
    MeshMetadataModel,
    SolverRunPayload,
    SolverRunParams,
    WorkflowModel,
)

ModelT = TypeVar("ModelT", bound=WorkflowModel)


def _first_error_message(exc: ValidationError) -> str:
    issue = exc.errors()[0]
    return str(issue.get("msg", "Invalid input."))


def _build_model(
    model_cls: type[ModelT],
    payload: dict[str, Any],
) -> tuple[ModelT | None, dict[str, Any] | None]:
    try:
        return model_cls.model_validate(payload), None
    except ValidationError as exc:
        return None, error(_first_error_message(exc))


def _payload_data(payload: WorkflowModel | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(payload, WorkflowModel):
        return payload.model_dump()
    return dict(payload)


def validate_generate_airfoil_geometry_inputs(
    payload: AirfoilGeometryPayload | Mapping[str, Any],
) -> tuple[AirfoilGeometryParams | None, dict[str, Any] | None]:
    return _build_model(AirfoilGeometryParams, _payload_data(payload))


def validate_generate_2d_mesh_inputs(
    payload: MeshGenerationPayload | Mapping[str, Any],
) -> tuple[MeshGenerationParams | None, dict[str, Any] | None]:
    return _build_model(MeshGenerationParams, _payload_data(payload))


def validate_run_cfd_solver_inputs(
    payload: SolverRunPayload | Mapping[str, Any],
) -> tuple[SolverRunParams | None, dict[str, Any] | None]:
    return _build_model(SolverRunParams, _payload_data(payload))


def validate_run_airfoil_workflow_inputs(
    payload: AirfoilWorkflowPayload | Mapping[str, Any],
) -> tuple[AirfoilWorkflowParams | None, dict[str, Any] | None]:
    return _build_model(AirfoilWorkflowParams, _payload_data(payload))


def validate_check_solver_results_inputs(
    payload: CheckSolverResultsPayload | Mapping[str, Any],
) -> tuple[CheckSolverResultsParams | None, dict[str, Any] | None]:
    return _build_model(CheckSolverResultsParams, _payload_data(payload))


def validate_geometry_metadata(
    metadata: dict[str, Any],
    *,
    source_name: str,
) -> tuple[GeometryMetadataModel | None, dict[str, Any] | None]:
    try:
        return (
            GeometryMetadataModel.model_validate(
                {
                    "naca_code": metadata.get("naca_code", ""),
                    "chord_length": metadata.get("chord_length", 1.0),
                }
            ),
            None,
        )
    except ValidationError as exc:
        issue = exc.errors()[0]
        if issue.get("loc") == ("naca_code",):
            return None, error(f"Could not infer a valid NACA code from {source_name}.")
        return None, error(f"Invalid geometry metadata: {_first_error_message(exc)}")


def validate_mesh_metadata(
    metadata: dict[str, Any],
) -> tuple[MeshMetadataModel | None, dict[str, Any] | None]:
    try:
        return (
            MeshMetadataModel.model_validate(
                {
                    "naca_code": metadata.get("naca_code", ""),
                    "chord_length": metadata.get("chord_length", 1.0),
                }
            ),
            None,
        )
    except ValidationError as exc:
        issue = exc.errors()[0]
        if issue.get("loc") == ("naca_code",):
            return None, error("Mesh metadata does not contain a valid NACA code.")
        return None, error(f"Invalid mesh metadata: {_first_error_message(exc)}")


__all__ = [
    "validate_generate_2d_mesh_inputs",
    "validate_generate_airfoil_geometry_inputs",
    "validate_geometry_metadata",
    "validate_mesh_metadata",
    "validate_check_solver_results_inputs",
    "validate_run_airfoil_workflow_inputs",
    "validate_run_cfd_solver_inputs",
]
