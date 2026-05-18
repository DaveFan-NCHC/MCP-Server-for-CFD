from __future__ import annotations

from typing import Any, Literal

from cfd_server.core.config import (
    MAX_SURROGATE_MACH,
    MESH_CELL_COUNTS,
    MESH_FORMATS,
    MODEL_SIZES,
    SOLVER_BACKENDS,
)
from cfd_server.core.validation import (
    error,
    finite_float,
    fraction,
    int_in_range,
    member,
    normalize_naca_code,
    optional_positive_float,
    positive_float,
    positive_int,
)

ValidationResponse = tuple[dict[str, Any] | None, dict[str, Any] | None]

_TURBULENCE_MODELS = {"euler", "navier_stokes", "rans"}


def _validation_failed(message: str, **extra: Any) -> ValidationResponse:
    return None, error(message, **extra)


def _validate_effective_neuralfoil_mach(
    *,
    solver_backend: str,
    velocity: float,
    speed_of_sound: float,
    mach: float | None,
) -> str | None:
    if solver_backend != "neuralfoil":
        return None

    effective_mach = mach if mach is not None else velocity / speed_of_sound
    if effective_mach >= MAX_SURROGATE_MACH:
        return (
            "Mach is outside this NeuralFoil PoC's supported range: "
            f"Mach must be < {MAX_SURROGATE_MACH:.1f} (got {effective_mach:.3f})."
        )
    return None


def validate_generate_airfoil_geometry_inputs(
    naca_code: str,
    chord_length: float = 1.0,
    n_points_per_side: int = 200,
    normalize_geometry: bool = True,
) -> ValidationResponse:
    naca_code, validation_error = normalize_naca_code(naca_code)
    if validation_error:
        return _validation_failed(validation_error)

    chord_length, validation_error = positive_float(chord_length, "chord_length")
    if validation_error:
        return _validation_failed(validation_error)

    n_points_per_side, validation_error = int_in_range(
        n_points_per_side,
        "n_points_per_side",
        min_value=20,
        max_value=1000,
    )
    if validation_error:
        return _validation_failed(validation_error)

    return (
        {
            "naca_code": naca_code,
            "chord_length": chord_length,
            "n_points_per_side": n_points_per_side,
            "normalize_geometry": bool(normalize_geometry),
        },
        None,
    )


def validate_generate_2d_mesh_inputs(
    geometry_id: str,
    domain_size: float = 15.0,
    mesh_density: Literal["coarse", "medium", "fine"] = "medium",
    mesh_format: Literal["placeholder", "su2"] = "placeholder",
    wake_length: float = 20.0,
    surface_points: int = 240,
    boundary_layer_layers: int = 30,
    first_cell_height: float | None = None,
    growth_rate: float = 1.2,
    target_y_plus: float | None = None,
    reference_reynolds_number: float | None = None,
    gmsh_timeout_seconds: int = 120,
) -> ValidationResponse:
    domain_size, validation_error = positive_float(domain_size, "domain_size")
    if validation_error:
        return _validation_failed(validation_error)

    wake_length, validation_error = positive_float(wake_length, "wake_length")
    if validation_error:
        return _validation_failed(validation_error)

    surface_points, validation_error = int_in_range(
        surface_points,
        "surface_points",
        min_value=20,
        max_value=5000,
    )
    if validation_error:
        return _validation_failed(validation_error)

    boundary_layer_layers, validation_error = int_in_range(
        boundary_layer_layers,
        "boundary_layer_layers",
        min_value=0,
        max_value=500,
    )
    if validation_error:
        return _validation_failed(validation_error)

    first_cell_height, validation_error = optional_positive_float(
        first_cell_height,
        "first_cell_height",
    )
    if validation_error:
        return _validation_failed(validation_error)

    growth_rate, validation_error = finite_float(
        growth_rate,
        "growth_rate",
        min_value=1.0,
        min_inclusive=False,
    )
    if validation_error:
        return _validation_failed(validation_error)

    target_y_plus, validation_error = optional_positive_float(
        target_y_plus,
        "target_y_plus",
    )
    if validation_error:
        return _validation_failed(validation_error)

    reference_reynolds_number, validation_error = optional_positive_float(
        reference_reynolds_number,
        "reference_reynolds_number",
    )
    if validation_error:
        return _validation_failed(validation_error)

    if mesh_density not in MESH_CELL_COUNTS:
        return _validation_failed(
            f"mesh_density must be one of: {', '.join(MESH_CELL_COUNTS)}."
        )

    mesh_format, validation_error = member(mesh_format, "mesh_format", MESH_FORMATS)
    if validation_error:
        return _validation_failed(validation_error)

    gmsh_timeout_seconds, validation_error = positive_int(
        gmsh_timeout_seconds,
        "gmsh_timeout_seconds",
    )
    if validation_error:
        return _validation_failed(validation_error)

    if (
        mesh_format == "su2"
        and boundary_layer_layers > 0
        and target_y_plus is not None
        and first_cell_height is None
        and reference_reynolds_number is None
    ):
        return _validation_failed(
            "target_y_plus requires reference_reynolds_number when "
            "first_cell_height is not provided for a Gmsh boundary-layer mesh."
        )

    return (
        {
            "geometry_id": geometry_id,
            "domain_size": domain_size,
            "mesh_density": mesh_density,
            "mesh_format": mesh_format,
            "wake_length": wake_length,
            "surface_points": surface_points,
            "boundary_layer_layers": boundary_layer_layers,
            "first_cell_height": first_cell_height,
            "growth_rate": growth_rate,
            "target_y_plus": target_y_plus,
            "reference_reynolds_number": reference_reynolds_number,
            "gmsh_timeout_seconds": gmsh_timeout_seconds,
        },
        None,
    )


def validate_run_cfd_solver_inputs(
    mesh_id: str,
    velocity: float,
    angle_of_attack: float,
    max_iterations: int = 1000,
    solver_backend: Literal["neuralfoil", "su2"] = "neuralfoil",
    reynolds_number: float | None = None,
    mach: float | None = None,
    kinematic_viscosity: float = 1.5e-5,
    speed_of_sound: float = 343.0,
    n_crit: float = 9.0,
    xtr_upper: float = 1.0,
    xtr_lower: float = 1.0,
    model_size: Literal[
        "xxsmall",
        "xsmall",
        "small",
        "medium",
        "large",
        "xlarge",
    ] = "large",
    include_360_deg_effects: bool = True,
    turbulence_model: Literal["EULER", "NAVIER_STOKES", "RANS"] = "RANS",
    cfl_number: float = 5.0,
    low_mach_prec: bool = False,
    convergence_residual: float = -6.0,
    su2_timeout_seconds: int = 900,
) -> ValidationResponse:
    solver_backend, validation_error = member(
        solver_backend,
        "solver_backend",
        SOLVER_BACKENDS,
    )
    if validation_error:
        return _validation_failed(validation_error)

    velocity, validation_error = positive_float(velocity, "velocity")
    if validation_error:
        return _validation_failed(validation_error)

    angle_of_attack, validation_error = finite_float(
        angle_of_attack,
        "angle_of_attack",
    )
    if validation_error:
        return _validation_failed(validation_error)

    max_iterations, validation_error = positive_int(max_iterations, "max_iterations")
    if validation_error:
        return _validation_failed(validation_error)

    turbulence_model, validation_error = member(
        turbulence_model,
        "turbulence_model",
        _TURBULENCE_MODELS,
    )
    if validation_error:
        return _validation_failed(validation_error)

    cfl_number, validation_error = positive_float(cfl_number, "cfl_number")
    if validation_error:
        return _validation_failed(validation_error)

    convergence_residual, validation_error = finite_float(
        convergence_residual,
        "convergence_residual",
    )
    if validation_error:
        return _validation_failed(validation_error)

    su2_timeout_seconds, validation_error = positive_int(
        su2_timeout_seconds,
        "su2_timeout_seconds",
    )
    if validation_error:
        return _validation_failed(validation_error)

    reynolds_number, validation_error = optional_positive_float(
        reynolds_number,
        "reynolds_number",
    )
    if validation_error:
        return _validation_failed(validation_error)

    if mach is not None:
        if solver_backend == "neuralfoil":
            mach, validation_error = finite_float(
                mach,
                "mach",
                min_value=0.0,
                max_value=MAX_SURROGATE_MACH,
                max_inclusive=False,
            )
        else:
            mach, validation_error = finite_float(mach, "mach", min_value=0.0)
        if validation_error:
            return _validation_failed(validation_error)

    kinematic_viscosity, validation_error = positive_float(
        kinematic_viscosity,
        "kinematic_viscosity",
    )
    if validation_error:
        return _validation_failed(validation_error)

    speed_of_sound, validation_error = positive_float(speed_of_sound, "speed_of_sound")
    if validation_error:
        return _validation_failed(validation_error)

    validation_error = _validate_effective_neuralfoil_mach(
        solver_backend=solver_backend,
        velocity=velocity,
        speed_of_sound=speed_of_sound,
        mach=mach,
    )
    if validation_error:
        return _validation_failed(validation_error)

    n_crit, validation_error = positive_float(n_crit, "n_crit")
    if validation_error:
        return _validation_failed(validation_error)

    xtr_upper, validation_error = fraction(xtr_upper, "xtr_upper")
    if validation_error:
        return _validation_failed(validation_error)

    xtr_lower, validation_error = fraction(xtr_lower, "xtr_lower")
    if validation_error:
        return _validation_failed(validation_error)

    model_size, validation_error = member(model_size, "model_size", MODEL_SIZES)
    if validation_error:
        return _validation_failed(validation_error)

    return (
        {
            "mesh_id": mesh_id,
            "velocity": velocity,
            "angle_of_attack": angle_of_attack,
            "max_iterations": max_iterations,
            "solver_backend": solver_backend,
            "reynolds_number": reynolds_number,
            "mach": mach,
            "kinematic_viscosity": kinematic_viscosity,
            "speed_of_sound": speed_of_sound,
            "n_crit": n_crit,
            "xtr_upper": xtr_upper,
            "xtr_lower": xtr_lower,
            "model_size": model_size,
            "include_360_deg_effects": bool(include_360_deg_effects),
            "turbulence_model": turbulence_model.upper(),
            "cfl_number": cfl_number,
            "low_mach_prec": bool(low_mach_prec),
            "convergence_residual": convergence_residual,
            "su2_timeout_seconds": su2_timeout_seconds,
        },
        None,
    )


def validate_run_airfoil_workflow_inputs(
    naca_code: str,
    velocity: float,
    angle_of_attack: float,
    chord_length: float = 1.0,
    n_points_per_side: int = 180,
    normalize_geometry: bool = True,
    mesh_density: Literal["coarse", "medium", "fine"] = "medium",
    mesh_format: Literal["placeholder", "su2"] = "placeholder",
    domain_size: float = 15.0,
    wake_length: float = 20.0,
    surface_points: int = 240,
    boundary_layer_layers: int = 0,
    first_cell_height: float | None = None,
    growth_rate: float = 1.2,
    target_y_plus: float | None = None,
    reference_reynolds_number: float | None = None,
    gmsh_timeout_seconds: int = 120,
    solver_backend: Literal["neuralfoil", "su2"] = "neuralfoil",
    reynolds_number: float | None = None,
    mach: float | None = None,
    max_iterations: int = 1000,
    turbulence_model: Literal["EULER", "NAVIER_STOKES", "RANS"] = "RANS",
    cfl_number: float = 5.0,
    low_mach_prec: bool = False,
    convergence_residual: float = -6.0,
    su2_timeout_seconds: int = 900,
) -> ValidationResponse:
    solver_backend, validation_error = member(
        solver_backend,
        "solver_backend",
        SOLVER_BACKENDS,
    )
    if validation_error:
        return _validation_failed(validation_error)

    mesh_format, validation_error = member(mesh_format, "mesh_format", MESH_FORMATS)
    if validation_error:
        return _validation_failed(validation_error)

    if solver_backend == "su2" and mesh_format == "placeholder":
        mesh_format = "su2"

    return (
        {
            "naca_code": naca_code,
            "velocity": velocity,
            "angle_of_attack": angle_of_attack,
            "chord_length": chord_length,
            "n_points_per_side": n_points_per_side,
            "normalize_geometry": bool(normalize_geometry),
            "mesh_density": mesh_density,
            "mesh_format": mesh_format,
            "domain_size": domain_size,
            "wake_length": wake_length,
            "surface_points": surface_points,
            "boundary_layer_layers": boundary_layer_layers,
            "first_cell_height": first_cell_height,
            "growth_rate": growth_rate,
            "target_y_plus": target_y_plus,
            "reference_reynolds_number": reference_reynolds_number,
            "gmsh_timeout_seconds": gmsh_timeout_seconds,
            "solver_backend": solver_backend,
            "reynolds_number": reynolds_number,
            "mach": mach,
            "max_iterations": max_iterations,
            "turbulence_model": turbulence_model,
            "cfl_number": cfl_number,
            "low_mach_prec": bool(low_mach_prec),
            "convergence_residual": convergence_residual,
            "su2_timeout_seconds": su2_timeout_seconds,
        },
        None,
    )


def validate_geometry_metadata(
    metadata: dict[str, Any],
    *,
    source_name: str,
) -> ValidationResponse:
    naca_code, validation_error = normalize_naca_code(metadata.get("naca_code", ""))
    if validation_error:
        return _validation_failed(f"Could not infer a valid NACA code from {source_name}.")

    chord_length, validation_error = positive_float(
        metadata.get("chord_length", 1.0),
        "chord_length",
    )
    if validation_error:
        return _validation_failed(f"Invalid geometry metadata: {validation_error}")

    return (
        {
            "naca_code": naca_code,
            "chord_length": chord_length,
        },
        None,
    )


def validate_mesh_metadata(metadata: dict[str, Any]) -> ValidationResponse:
    naca_code, validation_error = normalize_naca_code(metadata.get("naca_code", ""))
    if validation_error:
        return _validation_failed("Mesh metadata does not contain a valid NACA code.")

    chord_length, validation_error = positive_float(
        metadata.get("chord_length", 1.0),
        "chord_length",
    )
    if validation_error:
        return _validation_failed(f"Invalid mesh metadata: {validation_error}")

    return (
        {
            "naca_code": naca_code,
            "chord_length": chord_length,
        },
        None,
    )


__all__ = [
    "validate_generate_2d_mesh_inputs",
    "validate_generate_airfoil_geometry_inputs",
    "validate_geometry_metadata",
    "validate_mesh_metadata",
    "validate_run_airfoil_workflow_inputs",
    "validate_run_cfd_solver_inputs",
]
