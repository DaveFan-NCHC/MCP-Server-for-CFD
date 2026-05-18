from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationInfo, field_validator, model_validator
from pydantic_core import PydanticCustomError

from cfd_server.core.validation import finite_float, int_in_range, member

VALID_PLOT_KINDS = {
    "dashboard",
    "cp",
    "polar",
    "drag_polar",
    "summary",
    "mesh",
    "field",
    "mach",
    "pressure",
}
VALID_IMAGE_FORMATS = {"png", "jpeg"}


def _validation_error(message: str) -> PydanticCustomError:
    return PydanticCustomError("visualization_validation", message)


def _validate_finite_float(
    value: Any,
    name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    min_inclusive: bool = True,
    max_inclusive: bool = True,
) -> float:
    parsed, validation_error = finite_float(
        value,
        name,
        min_value=min_value,
        max_value=max_value,
        min_inclusive=min_inclusive,
        max_inclusive=max_inclusive,
    )
    if validation_error:
        raise _validation_error(validation_error)
    return float(parsed)


def _validate_int_in_range(
    value: Any,
    name: str,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    parsed, validation_error = int_in_range(
        value,
        name,
        min_value=min_value,
        max_value=max_value,
    )
    if validation_error:
        raise _validation_error(validation_error)
    return int(parsed)


def _validate_member(value: Any, name: str, allowed: set[str]) -> str:
    parsed, validation_error = member(value, name, allowed)
    if validation_error:
        raise _validation_error(validation_error)
    return str(parsed)


class VisualizationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class VisualizeCfdResultsPayload(VisualizationModel):
    job_id: str
    plot_kind: str = "dashboard"
    alpha_min: float = -10.0
    alpha_max: float = 20.0
    alpha_points: int = 31
    image_format: str = "jpeg"


class VisualizeCfdResultsParams(VisualizeCfdResultsPayload):
    @field_validator("job_id", mode="before")
    @classmethod
    def _normalize_job_id(cls, value: Any) -> str:
        parsed = str(value).strip()
        if not parsed:
            raise _validation_error(
                "job_id is required. Pass the exact job_id returned by run_cfd_solver "
                "or run_airfoil_workflow."
            )
        return parsed

    @field_validator("plot_kind", mode="before")
    @classmethod
    def _normalize_plot_kind(cls, value: Any) -> str:
        return _validate_member(value, "plot_kind", VALID_PLOT_KINDS)

    @field_validator("alpha_min", "alpha_max", mode="before")
    @classmethod
    def _normalize_alpha_bounds(cls, value: Any, info: ValidationInfo) -> float:
        return _validate_finite_float(value, info.field_name)

    @field_validator("alpha_points", mode="before")
    @classmethod
    def _normalize_alpha_points(cls, value: Any) -> int:
        return _validate_int_in_range(
            value,
            "alpha_points",
            min_value=2,
            max_value=361,
        )

    @field_validator("image_format", mode="before")
    @classmethod
    def _normalize_image_format(cls, value: Any) -> str:
        return _validate_member(value, "image_format", VALID_IMAGE_FORMATS)

    @model_validator(mode="after")
    def _validate_alpha_range(self) -> VisualizeCfdResultsParams:
        if self.alpha_max <= self.alpha_min:
            raise _validation_error("alpha_max must be greater than alpha_min.")
        return self


class VisualizationArtifact(BaseModel):
    artifact_id: str
    filename: str
    mimeType: str
    size_bytes: int


class VisualizationResponse(BaseModel):
    status: Literal["success", "error"]
    summary: str
    artifact: VisualizationArtifact | None = None


__all__ = [
    "VALID_IMAGE_FORMATS",
    "VALID_PLOT_KINDS",
    "VisualizationArtifact",
    "VisualizationResponse",
    "VisualizeCfdResultsPayload",
    "VisualizeCfdResultsParams",
]
