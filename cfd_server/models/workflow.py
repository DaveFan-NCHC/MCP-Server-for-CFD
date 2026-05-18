from __future__ import annotations

from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from cfd_server.core.config import (
    AIR_KINEMATIC_VISCOSITY,
    DEFAULT_INCLUDE_360_DEG_EFFECTS,
    DEFAULT_MODEL_SIZE,
    DEFAULT_N_CRIT,
    DEFAULT_XTR_LOWER,
    DEFAULT_XTR_UPPER,
    MAX_SURROGATE_MACH,
    MESH_CELL_COUNTS,
    MESH_FORMATS,
    MODEL_SIZES,
    SOLVER_BACKENDS,
    SPEED_OF_SOUND,
)
from cfd_server.core.validation import (
    finite_float,
    fraction,
    int_in_range,
    member,
    normalize_naca_code,
    optional_positive_float,
    positive_float,
    positive_int,
)

_TURBULENCE_MODELS = {"euler", "navier_stokes", "rans"}


def _validation_error(message: str) -> PydanticCustomError:
    return PydanticCustomError("workflow_validation", message)


def _validate_naca_code(value: Any) -> str:
    parsed, validation_error = normalize_naca_code(value)
    if validation_error:
        raise _validation_error(validation_error)
    return str(parsed)


def _validate_positive_float(value: Any, name: str) -> float:
    parsed, validation_error = positive_float(value, name)
    if validation_error:
        raise _validation_error(validation_error)
    return float(parsed)


def _validate_optional_positive_float(value: Any, name: str) -> float | None:
    parsed, validation_error = optional_positive_float(value, name)
    if validation_error:
        raise _validation_error(validation_error)
    return None if parsed is None else float(parsed)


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


def _validate_fraction(value: Any, name: str) -> float:
    parsed, validation_error = fraction(value, name)
    if validation_error:
        raise _validation_error(validation_error)
    return float(parsed)


def _validate_positive_int(value: Any, name: str) -> int:
    parsed, validation_error = positive_int(value, name)
    if validation_error:
        raise _validation_error(validation_error)
    return int(parsed)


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


def _validate_required_string(value: Any, name: str, *, message: str | None = None) -> str:
    parsed = str(value).strip()
    if not parsed:
        raise _validation_error(message or f"{name} is required.")
    return parsed


def _effective_neuralfoil_mach(
    *,
    solver_backend: str,
    velocity: float,
    speed_of_sound: float,
    mach: float | None,
) -> float | None:
    if solver_backend != "neuralfoil":
        return None

    effective_mach = mach if mach is not None else velocity / speed_of_sound
    if effective_mach >= MAX_SURROGATE_MACH:
        raise _validation_error(
            "Mach is outside this NeuralFoil PoC's supported range: "
            f"Mach must be < {MAX_SURROGATE_MACH:.1f} (got {effective_mach:.3f})."
        )
    return effective_mach


class WorkflowModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AirfoilGeometryPayload(WorkflowModel):
    naca_code: str
    chord_length: float = 1.0
    n_points_per_side: int = 200
    normalize_geometry: bool = True


class AirfoilGeometryParams(AirfoilGeometryPayload):
    @field_validator("naca_code", mode="before")
    @classmethod
    def _normalize_naca_code(cls, value: Any) -> str:
        return _validate_naca_code(value)

    @field_validator("chord_length", mode="before")
    @classmethod
    def _normalize_chord_length(cls, value: Any) -> float:
        return _validate_positive_float(value, "chord_length")

    @field_validator("n_points_per_side", mode="before")
    @classmethod
    def _normalize_n_points_per_side(cls, value: Any) -> int:
        return _validate_int_in_range(
            value,
            "n_points_per_side",
            min_value=20,
            max_value=1000,
        )


class MeshGenerationPayload(WorkflowModel):
    geometry_id: str
    domain_size: float = 15.0
    mesh_density: str = "medium"
    mesh_format: str = "placeholder"
    wake_length: float = 20.0
    surface_points: int = 240
    boundary_layer_layers: int = 30
    first_cell_height: float | None = None
    growth_rate: float = 1.2
    target_y_plus: float | None = None
    reference_reynolds_number: float | None = None
    gmsh_timeout_seconds: int = 120


class MeshGenerationParams(MeshGenerationPayload):
    @field_validator("domain_size", "wake_length", mode="before")
    @classmethod
    def _normalize_positive_float_fields(cls, value: Any, info: ValidationInfo) -> float:
        return _validate_positive_float(value, info.field_name)

    @field_validator("surface_points", mode="before")
    @classmethod
    def _normalize_surface_points(cls, value: Any) -> int:
        return _validate_int_in_range(
            value,
            "surface_points",
            min_value=20,
            max_value=5000,
        )

    @field_validator("boundary_layer_layers", mode="before")
    @classmethod
    def _normalize_boundary_layer_layers(cls, value: Any) -> int:
        return _validate_int_in_range(
            value,
            "boundary_layer_layers",
            min_value=0,
            max_value=500,
        )

    @field_validator(
        "first_cell_height",
        "target_y_plus",
        "reference_reynolds_number",
        mode="before",
    )
    @classmethod
    def _normalize_optional_positive_float_fields(
        cls,
        value: Any,
        info: ValidationInfo,
    ) -> float | None:
        return _validate_optional_positive_float(value, info.field_name)

    @field_validator("growth_rate", mode="before")
    @classmethod
    def _normalize_growth_rate(cls, value: Any) -> float:
        return _validate_finite_float(
            value,
            "growth_rate",
            min_value=1.0,
            min_inclusive=False,
        )

    @field_validator("mesh_format", mode="before")
    @classmethod
    def _normalize_mesh_format(cls, value: Any) -> str:
        return _validate_member(value, "mesh_format", MESH_FORMATS)

    @field_validator("gmsh_timeout_seconds", mode="before")
    @classmethod
    def _normalize_gmsh_timeout_seconds(cls, value: Any) -> int:
        return _validate_positive_int(value, "gmsh_timeout_seconds")

    @field_validator("mesh_density", mode="before")
    @classmethod
    def _normalize_mesh_density(cls, value: Any) -> str:
        parsed = str(value).strip().lower()
        if parsed not in MESH_CELL_COUNTS:
            raise _validation_error(
                f"mesh_density must be one of: {', '.join(MESH_CELL_COUNTS)}."
            )
        return parsed

    @model_validator(mode="after")
    def _validate_boundary_layer_dependencies(self) -> MeshGenerationParams:
        if (
            self.mesh_format == "su2"
            and self.boundary_layer_layers > 0
            and self.target_y_plus is not None
            and self.first_cell_height is None
            and self.reference_reynolds_number is None
        ):
            raise _validation_error(
                "target_y_plus requires reference_reynolds_number when "
                "first_cell_height is not provided for a Gmsh boundary-layer mesh."
            )
        return self


class SolverRunPayload(WorkflowModel):
    mesh_id: str
    velocity: float
    angle_of_attack: float
    max_iterations: int = 1000
    solver_backend: str = "neuralfoil"
    reynolds_number: float | None = None
    mach: float | None = None
    kinematic_viscosity: float = AIR_KINEMATIC_VISCOSITY
    speed_of_sound: float = SPEED_OF_SOUND
    n_crit: float = DEFAULT_N_CRIT
    xtr_upper: float = DEFAULT_XTR_UPPER
    xtr_lower: float = DEFAULT_XTR_LOWER
    model_size: str = DEFAULT_MODEL_SIZE
    include_360_deg_effects: bool = DEFAULT_INCLUDE_360_DEG_EFFECTS
    turbulence_model: str = "RANS"
    cfl_number: float = 5.0
    low_mach_prec: bool = False
    convergence_residual: float = -6.0
    su2_timeout_seconds: int = 900


class SolverRunParams(SolverRunPayload):
    @field_validator("solver_backend", mode="before")
    @classmethod
    def _normalize_solver_backend(cls, value: Any) -> str:
        return _validate_member(value, "solver_backend", SOLVER_BACKENDS)

    @field_validator(
        "velocity",
        "kinematic_viscosity",
        "speed_of_sound",
        "n_crit",
        "cfl_number",
        mode="before",
    )
    @classmethod
    def _normalize_positive_float_fields(cls, value: Any, info: ValidationInfo) -> float:
        return _validate_positive_float(value, info.field_name)

    @field_validator("angle_of_attack", "convergence_residual", mode="before")
    @classmethod
    def _normalize_finite_float_fields(cls, value: Any, info: ValidationInfo) -> float:
        return _validate_finite_float(value, info.field_name)

    @field_validator("max_iterations", "su2_timeout_seconds", mode="before")
    @classmethod
    def _normalize_positive_int_fields(cls, value: Any, info: ValidationInfo) -> int:
        return _validate_positive_int(value, info.field_name)

    @field_validator("reynolds_number", mode="before")
    @classmethod
    def _normalize_reynolds_number(cls, value: Any) -> float | None:
        return _validate_optional_positive_float(value, "reynolds_number")

    @field_validator("mach", mode="before")
    @classmethod
    def _normalize_mach(cls, value: Any) -> float | None:
        if value is None:
            return None
        return _validate_finite_float(value, "mach", min_value=0.0)

    @field_validator("xtr_upper", "xtr_lower", mode="before")
    @classmethod
    def _normalize_fraction_fields(cls, value: Any, info: ValidationInfo) -> float:
        return _validate_fraction(value, info.field_name)

    @field_validator("model_size", mode="before")
    @classmethod
    def _normalize_model_size(cls, value: Any) -> str:
        return _validate_member(value, "model_size", MODEL_SIZES)

    @field_validator("turbulence_model", mode="before")
    @classmethod
    def _normalize_turbulence_model(cls, value: Any) -> str:
        return _validate_member(value, "turbulence_model", _TURBULENCE_MODELS).upper()

    @model_validator(mode="after")
    def _validate_solver_constraints(self) -> SolverRunParams:
        if self.mach is not None and self.solver_backend == "neuralfoil":
            _validate_finite_float(
                self.mach,
                "mach",
                min_value=0.0,
                max_value=MAX_SURROGATE_MACH,
                max_inclusive=False,
            )

        _effective_neuralfoil_mach(
            solver_backend=self.solver_backend,
            velocity=self.velocity,
            speed_of_sound=self.speed_of_sound,
            mach=self.mach,
        )
        return self


class AirfoilWorkflowPayload(WorkflowModel):
    naca_code: str
    velocity: float
    angle_of_attack: float
    chord_length: float = 1.0
    n_points_per_side: int = 180
    normalize_geometry: bool = True
    mesh_density: str = "medium"
    mesh_format: str = "placeholder"
    domain_size: float = 15.0
    wake_length: float = 20.0
    surface_points: int = 240
    boundary_layer_layers: int = 0
    first_cell_height: float | None = None
    growth_rate: float = 1.2
    target_y_plus: float | None = None
    reference_reynolds_number: float | None = None
    gmsh_timeout_seconds: int = 120
    solver_backend: str = "neuralfoil"
    reynolds_number: float | None = None
    mach: float | None = None
    max_iterations: int = 1000
    turbulence_model: str = "RANS"
    cfl_number: float = 5.0
    low_mach_prec: bool = False
    convergence_residual: float = -6.0
    su2_timeout_seconds: int = 900


class AirfoilWorkflowParams(AirfoilWorkflowPayload):
    @field_validator("naca_code", mode="before")
    @classmethod
    def _normalize_naca_code(cls, value: Any) -> str:
        return _validate_naca_code(value)

    @field_validator("solver_backend", mode="before")
    @classmethod
    def _normalize_solver_backend(cls, value: Any) -> str:
        return _validate_member(value, "solver_backend", SOLVER_BACKENDS)

    @field_validator("mesh_format", mode="before")
    @classmethod
    def _normalize_mesh_format(cls, value: Any) -> str:
        return _validate_member(value, "mesh_format", MESH_FORMATS)

    @field_validator("mesh_density", mode="before")
    @classmethod
    def _normalize_mesh_density(cls, value: Any) -> str:
        parsed = str(value).strip().lower()
        if parsed not in MESH_CELL_COUNTS:
            raise _validation_error(
                f"mesh_density must be one of: {', '.join(MESH_CELL_COUNTS)}."
            )
        return parsed

    @field_validator("chord_length", "velocity", "domain_size", "wake_length", mode="before")
    @classmethod
    def _normalize_positive_float_fields(cls, value: Any, info: ValidationInfo) -> float:
        return _validate_positive_float(value, info.field_name)

    @field_validator("angle_of_attack", "growth_rate", "convergence_residual", mode="before")
    @classmethod
    def _normalize_select_float_fields(cls, value: Any, info: ValidationInfo) -> float:
        if info.field_name == "growth_rate":
            return _validate_finite_float(
                value,
                "growth_rate",
                min_value=1.0,
                min_inclusive=False,
            )
        return _validate_finite_float(value, info.field_name)

    @field_validator("n_points_per_side", mode="before")
    @classmethod
    def _normalize_n_points_per_side(cls, value: Any) -> int:
        return _validate_int_in_range(
            value,
            "n_points_per_side",
            min_value=20,
            max_value=1000,
        )

    @field_validator("surface_points", mode="before")
    @classmethod
    def _normalize_surface_points(cls, value: Any) -> int:
        return _validate_int_in_range(
            value,
            "surface_points",
            min_value=20,
            max_value=5000,
        )

    @field_validator("boundary_layer_layers", mode="before")
    @classmethod
    def _normalize_boundary_layer_layers(cls, value: Any) -> int:
        return _validate_int_in_range(
            value,
            "boundary_layer_layers",
            min_value=0,
            max_value=500,
        )

    @field_validator("max_iterations", "gmsh_timeout_seconds", "su2_timeout_seconds", mode="before")
    @classmethod
    def _normalize_positive_int_fields(cls, value: Any, info: ValidationInfo) -> int:
        return _validate_positive_int(value, info.field_name)

    @field_validator(
        "first_cell_height",
        "target_y_plus",
        "reference_reynolds_number",
        "reynolds_number",
        mode="before",
    )
    @classmethod
    def _normalize_optional_positive_float_fields(
        cls,
        value: Any,
        info: ValidationInfo,
    ) -> float | None:
        return _validate_optional_positive_float(value, info.field_name)

    @field_validator("mach", mode="before")
    @classmethod
    def _normalize_mach(cls, value: Any) -> float | None:
        if value is None:
            return None
        return _validate_finite_float(value, "mach", min_value=0.0)

    @field_validator("turbulence_model", mode="before")
    @classmethod
    def _normalize_turbulence_model(cls, value: Any) -> str:
        return _validate_member(value, "turbulence_model", _TURBULENCE_MODELS).upper()

    @model_validator(mode="after")
    def _normalize_and_validate_cross_field_rules(self) -> AirfoilWorkflowParams:
        normalized = self
        if normalized.solver_backend == "su2" and normalized.mesh_format == "placeholder":
            normalized = normalized.model_copy(update={"mesh_format": "su2"})

        MeshGenerationParams.model_validate(
            {
                "geometry_id": "__workflow__",
                "domain_size": normalized.domain_size,
                "mesh_density": normalized.mesh_density,
                "mesh_format": normalized.mesh_format,
                "wake_length": normalized.wake_length,
                "surface_points": normalized.surface_points,
                "boundary_layer_layers": normalized.boundary_layer_layers,
                "first_cell_height": normalized.first_cell_height,
                "growth_rate": normalized.growth_rate,
                "target_y_plus": normalized.target_y_plus,
                "reference_reynolds_number": normalized.reference_reynolds_number,
                "gmsh_timeout_seconds": normalized.gmsh_timeout_seconds,
            }
        )

        SolverRunParams.model_validate(
            {
                "mesh_id": "__workflow__",
                "velocity": normalized.velocity,
                "angle_of_attack": normalized.angle_of_attack,
                "max_iterations": normalized.max_iterations,
                "solver_backend": normalized.solver_backend,
                "reynolds_number": normalized.reynolds_number,
                "mach": normalized.mach,
                "turbulence_model": normalized.turbulence_model,
                "cfl_number": normalized.cfl_number,
                "low_mach_prec": normalized.low_mach_prec,
                "convergence_residual": normalized.convergence_residual,
                "su2_timeout_seconds": normalized.su2_timeout_seconds,
            }
        )

        return normalized

    def to_geometry_params(self) -> AirfoilGeometryParams:
        return AirfoilGeometryParams.model_construct(
            naca_code=self.naca_code,
            chord_length=self.chord_length,
            n_points_per_side=self.n_points_per_side,
            normalize_geometry=self.normalize_geometry,
        )

    def to_mesh_params(self, *, geometry_id: str) -> MeshGenerationParams:
        return MeshGenerationParams.model_construct(
            geometry_id=geometry_id,
            domain_size=self.domain_size,
            mesh_density=self.mesh_density,
            mesh_format=self.mesh_format,
            wake_length=self.wake_length,
            surface_points=self.surface_points,
            boundary_layer_layers=self.boundary_layer_layers,
            first_cell_height=self.first_cell_height,
            growth_rate=self.growth_rate,
            target_y_plus=self.target_y_plus,
            reference_reynolds_number=self.reference_reynolds_number,
            gmsh_timeout_seconds=self.gmsh_timeout_seconds,
        )

    def to_solver_params(self, *, mesh_id: str) -> SolverRunParams:
        return SolverRunParams.model_construct(
            mesh_id=mesh_id,
            velocity=self.velocity,
            angle_of_attack=self.angle_of_attack,
            max_iterations=self.max_iterations,
            solver_backend=self.solver_backend,
            reynolds_number=self.reynolds_number,
            mach=self.mach,
            kinematic_viscosity=AIR_KINEMATIC_VISCOSITY,
            speed_of_sound=SPEED_OF_SOUND,
            n_crit=DEFAULT_N_CRIT,
            xtr_upper=DEFAULT_XTR_UPPER,
            xtr_lower=DEFAULT_XTR_LOWER,
            model_size=DEFAULT_MODEL_SIZE,
            include_360_deg_effects=DEFAULT_INCLUDE_360_DEG_EFFECTS,
            turbulence_model=self.turbulence_model,
            cfl_number=self.cfl_number,
            low_mach_prec=self.low_mach_prec,
            convergence_residual=self.convergence_residual,
            su2_timeout_seconds=self.su2_timeout_seconds,
        )


class CheckSolverResultsPayload(WorkflowModel):
    job_id: str


class CheckSolverResultsParams(CheckSolverResultsPayload):
    @field_validator("job_id", mode="before")
    @classmethod
    def _normalize_job_id(cls, value: Any) -> str:
        return _validate_required_string(
            value,
            "job_id",
            message=(
                "job_id is required. Pass the exact job_id returned by "
                "run_cfd_solver or run_airfoil_workflow."
            ),
        )


class GeometryMetadataModel(WorkflowModel):
    naca_code: str
    chord_length: float

    @field_validator("naca_code", mode="before")
    @classmethod
    def _normalize_naca_code(cls, value: Any) -> str:
        return _validate_naca_code(value)

    @field_validator("chord_length", mode="before")
    @classmethod
    def _normalize_chord_length(cls, value: Any) -> float:
        return _validate_positive_float(value, "chord_length")


class MeshMetadataModel(WorkflowModel):
    naca_code: str
    chord_length: float

    @field_validator("naca_code", mode="before")
    @classmethod
    def _normalize_naca_code(cls, value: Any) -> str:
        return _validate_naca_code(value)

    @field_validator("chord_length", mode="before")
    @classmethod
    def _normalize_chord_length(cls, value: Any) -> float:
        return _validate_positive_float(value, "chord_length")


class WorkflowErrorResponse(WorkflowModel):
    status: Literal["error"] = "error"
    message: str
    hint: str | None = None
    expected_mesh_suffix: str | None = None
    solver_backend: str | None = None
    mesh_stats: dict[str, Any] | None = None


class AirfoilGeometryResponse(WorkflowModel):
    status: Literal["success"] = "success"
    geometry_id: str
    naca_code: str
    chord_length: float
    n_points: int
    n_points_per_side: int
    normalized: bool


class MeshGenerationResponse(WorkflowModel):
    status: Literal["success"] = "success"
    mesh_id: str
    geometry_id: str
    naca_code: str
    chord_length: float
    domain_size: float
    wake_length: float
    mesh_density: str
    mesh_format: str
    mesh_generator: str
    surface_points: int
    boundary_layer_layers: int
    first_cell_height: float | None = None
    resolved_first_cell_height: float | None = None
    first_cell_height_source: str | None = None
    growth_rate: float
    target_y_plus: float | None = None
    reference_reynolds_number: float | None = None
    total_cells: int
    quality_report: str
    solver_effective: bool
    note: str
    has_mesh_preview: bool
    mesh_stats: dict[str, Any] | None = None
    mesh_image_error: str | None = None


class SolverResponse(WorkflowModel):
    status: Literal["converged", "submitted", "running", "failed", "error", "unknown"]
    job_id: str | None = None
    is_converged: bool | None = None
    simulation_model: str | None = None
    solver_backend: str | None = None
    mesh_solver_effective: bool | None = None
    message: str | None = None
    hint: str | None = None
    expected_mesh_suffix: str | None = None
    reynolds: float | None = None
    reynolds_source: str | None = None
    mach: float | None = None
    mach_source: str | None = None
    n_crit: float | None = None
    xtr_upper: float | None = None
    xtr_lower: float | None = None
    model_size: str | None = None
    include_360_deg_effects: bool | None = None
    turbulence_model: str | None = None
    cfl_number: float | None = None
    low_mach_prec: bool | None = None
    convergence_residual: float | None = None
    next_step: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    updated_at: str | None = None
    note: str | None = None
    cl: float | None = None
    cd: float | None = None
    cm: float | None = None
    cpmin: float | None = None
    transition_top_x_over_c: float | None = None
    transition_bot_x_over_c: float | None = None
    solver_error: dict[str, Any] | None = None


class WorkflowRunResponse(WorkflowModel):
    status: Literal["converged", "submitted", "running", "error"]
    workflow: str | None = None
    job_id: str | None = None
    geometry_id: str | None = None
    mesh_id: str | None = None
    solver_backend: str | None = None
    failed_step: str | None = None
    geometry: AirfoilGeometryResponse | WorkflowErrorResponse | None = None
    mesh: MeshGenerationResponse | WorkflowErrorResponse | None = None
    solver: SolverResponse | None = None
    next_step: str | None = None


GeometryServiceResponse = AirfoilGeometryResponse | WorkflowErrorResponse
MeshServiceResponse = MeshGenerationResponse | WorkflowErrorResponse


__all__ = [
    "AirfoilGeometryResponse",
    "AirfoilGeometryPayload",
    "AirfoilGeometryParams",
    "GeometryServiceResponse",
    "AirfoilWorkflowPayload",
    "AirfoilWorkflowParams",
    "CheckSolverResultsPayload",
    "CheckSolverResultsParams",
    "GeometryMetadataModel",
    "MeshGenerationResponse",
    "MeshGenerationPayload",
    "MeshGenerationParams",
    "MeshServiceResponse",
    "MeshMetadataModel",
    "SolverResponse",
    "SolverRunPayload",
    "SolverRunParams",
    "WorkflowErrorResponse",
    "WorkflowRunResponse",
]
