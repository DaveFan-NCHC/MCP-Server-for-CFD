from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GenerateAirfoilGeometryRequest(StrictModel):
    naca_code: str
    chord_length: float = 1.0
    n_points_per_side: int = 200
    normalize_geometry: bool = True


class Generate2DMeshRequest(StrictModel):
    geometry_file: str
    domain_size: float = 15.0
    mesh_density: Literal["coarse", "medium", "fine"] = "medium"
    mesh_format: Literal["placeholder", "su2"] = "placeholder"
    wake_length: float = 20.0
    surface_points: int = 240
    boundary_layer_layers: int = 30
    first_cell_height: float | None = None
    growth_rate: float = 1.2
    target_y_plus: float | None = None
    reference_reynolds_number: float | None = None
    gmsh_timeout_seconds: int = 120


class RunCfdSolverRequest(StrictModel):
    mesh_file: str
    velocity: float
    angle_of_attack: float
    max_iterations: int = 1000
    solver_backend: Literal["neuralfoil", "su2"] = "neuralfoil"
    reynolds_number: float | None = None
    mach: float | None = None
    kinematic_viscosity: float = 1.5e-5
    speed_of_sound: float = 343.0
    n_crit: float = 9.0
    xtr_upper: float = 1.0
    xtr_lower: float = 1.0
    model_size: Literal[
        "xxsmall",
        "xsmall",
        "small",
        "medium",
        "large",
        "xlarge",
    ] = "large"
    include_360_deg_effects: bool = True
    turbulence_model: Literal["EULER", "NAVIER_STOKES", "RANS"] = "RANS"
    cfl_number: float = 5.0
    low_mach_prec: bool = False
    convergence_residual: float = -6.0
    su2_timeout_seconds: int = 900


class RunAirfoilWorkflowRequest(StrictModel):
    naca_code: str
    velocity: float
    angle_of_attack: float
    chord_length: float = 1.0
    n_points_per_side: int = 180
    normalize_geometry: bool = True
    mesh_density: Literal["coarse", "medium", "fine"] = "medium"
    mesh_format: Literal["placeholder", "su2"] = "placeholder"
    domain_size: float = 15.0
    wake_length: float = 20.0
    surface_points: int = 240
    boundary_layer_layers: int = 0
    first_cell_height: float | None = None
    growth_rate: float = 1.2
    target_y_plus: float | None = None
    reference_reynolds_number: float | None = None
    gmsh_timeout_seconds: int = 120
    solver_backend: Literal["neuralfoil", "su2"] = "neuralfoil"
    reynolds_number: float | None = None
    mach: float | None = None
    max_iterations: int = 1000
    turbulence_model: Literal["EULER", "NAVIER_STOKES", "RANS"] = "RANS"
    cfl_number: float = 5.0
    low_mach_prec: bool = False
    convergence_residual: float = -6.0
    su2_timeout_seconds: int = 900


class VisualizeCfdResultsRequest(StrictModel):
    job_id: str
    plot_kind: Literal[
        "dashboard",
        "cp",
        "polar",
        "drag_polar",
        "summary",
        "mesh",
        "field",
        "mach",
        "pressure",
    ] = "dashboard"
    alpha_min: float = -10.0
    alpha_max: float = 20.0
    alpha_points: int = 31
    image_format: Literal["png", "jpeg"] = "jpeg"
