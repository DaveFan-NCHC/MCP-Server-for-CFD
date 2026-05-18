"""
CFD HTTP Server - NeuralFoil-backed PoC.

Endpoints call this service layer for:
  1. generate_airfoil_geometry
  2. generate_2d_mesh         (placeholder or Gmsh-generated SU2 mesh)
  3. run_cfd_solver
  4. check_solver_results
  5. visualize_cfd_results
  6. run_airfoil_workflow     (one-shot geometry -> mesh -> solver workflow)
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import uuid
from pathlib import Path

import aerosandbox as asb

from cfd_server.core.config import (
    DEFAULT_INCLUDE_360_DEG_EFFECTS,
    DEFAULT_MODEL_SIZE,
    DEFAULT_N_CRIT,
    DEFAULT_XTR_LOWER,
    DEFAULT_XTR_UPPER,
    MESH_CELL_COUNTS,
    WORKSPACE,
)
from cfd_server.app.validators.workflow import (
    validate_geometry_metadata,
    validate_mesh_metadata,
)
from cfd_server.models.workflow import (
    AirfoilGeometryParams,
    AirfoilGeometryResponse,
    AirfoilWorkflowParams,
    CheckSolverResultsParams,
    GeometryServiceResponse,
    MeshGenerationParams,
    MeshGenerationResponse,
    MeshServiceResponse,
    SolverResponse,
    SolverRunParams,
    WorkflowErrorResponse,
    WorkflowRunResponse,
)
from cfd_server.mesh.gmsh import GmshMeshSettings, generate_su2_mesh
from cfd_server.solvers.neuralfoil import (
    NeuralFoilSettings,
    extract_cp_distribution,
    run_neuralfoil,
)
from cfd_server.visualization.mesh import render_mesh_preview
from cfd_server.core.storage import (
    geometry_metadata,
    mesh_metadata,
    mesh_metadata_path,
    register_geometry,
    register_mesh,
    resolve_geometry_path,
    resolve_job,
    resolve_mesh_path,
    store_job,
    write_json,
)
from cfd_server.solvers.su2 import SU2Settings, run_su2_case

_SOLVER_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cfd-solver")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _workflow_error(
    message: str,
    *,
    hint: str | None = None,
    expected_mesh_suffix: str | None = None,
    solver_backend: str | None = None,
    mesh_stats: dict | None = None,
) -> WorkflowErrorResponse:
    return WorkflowErrorResponse(
        message=message,
        hint=hint,
        expected_mesh_suffix=expected_mesh_suffix,
        solver_backend=solver_backend,
        mesh_stats=mesh_stats,
    )


def _add_mesh_preview(result: dict, *, mesh_file: Path, geometry_file: Path) -> dict:
    image_file = mesh_file.with_suffix(".png")
    try:
        render_mesh_preview(
            mesh_file=mesh_file,
            geometry_file=geometry_file,
            output_file=image_file,
            naca_code=str(result["naca_code"]),
            chord_length=float(result["chord_length"]),
            domain_size=float(result["domain_size"]),
            mesh_density=str(result["mesh_density"]),
            mesh_format=str(result["mesh_format"]),
        )
        result["mesh_image_file"] = str(image_file)
    except Exception as e:
        result["mesh_image_error"] = str(e)
    return result


def _public_mesh_result(metadata: dict) -> MeshGenerationResponse:
    public = dict(metadata)
    for key in (
        "mesh_file",
        "geometry_file",
        "mesh_image_file",
        "geo_file",
        "gmsh_stdout_log",
        "gmsh_stderr_log",
        "gmsh_command",
    ):
        public.pop(key, None)
    public["has_mesh_preview"] = bool(metadata.get("mesh_image_file"))
    return MeshGenerationResponse.model_validate(public)


def _generate_airfoil_geometry(params: AirfoilGeometryParams) -> GeometryServiceResponse:
    try:
        af = asb.Airfoil(name=f"naca{params.naca_code}")
        if af.coordinates is None:
            return _workflow_error(
                f"NACA {params.naca_code} is not available from the current geometry backend.",
                hint=(
                    "Use a supported 4/5-digit code such as '0012', '2412', "
                    "or '23012'. NACA 6-series geometry is not supported yet."
                ),
            )
        if params.normalize_geometry:
            af = af.normalize()
        af = af.repanel(n_points_per_side=params.n_points_per_side)
        coords = af.coordinates * params.chord_length

        geometry_id = f"geom_{uuid.uuid4().hex[:12]}"
        out_dir = WORKSPACE / "geometries" / geometry_id
        out_dir.mkdir(parents=True)
        dat_path = out_dir / f"naca{params.naca_code}.dat"
        with open(dat_path, "w", encoding="utf-8") as f:
            f.write(f"NACA {params.naca_code} chord={params.chord_length}\n")
            for x, y in coords:
                f.write(f"{x:.6f} {y:.6f}\n")

        result = AirfoilGeometryResponse(
            geometry_id=geometry_id,
            naca_code=params.naca_code,
            chord_length=params.chord_length,
            n_points=len(coords),
            n_points_per_side=params.n_points_per_side,
            normalized=params.normalize_geometry,
        )
        metadata = {**result.model_dump(), "file_path": str(dat_path)}
        write_json(out_dir / "geometry.json", metadata)
        register_geometry(geometry_id, dat_path)
        return result
    except Exception as e:
        return _workflow_error(str(e))


def _generate_2d_mesh(params: MeshGenerationParams) -> MeshServiceResponse:
    geom_path = resolve_geometry_path(params.geometry_id)
    if geom_path is None:
        return _workflow_error(
            f"Geometry not found: {params.geometry_id}",
            hint=(
                "Call generate_airfoil_geometry first, then pass its geometry_id. "
                "Do not guess filenames. Prefer run_airfoil_workflow to avoid "
                "file handoff mistakes."
            ),
        )

    geom_meta = geometry_metadata(geom_path)
    validated_geom_meta, error_response = validate_geometry_metadata(
        geom_meta,
        source_name=geom_path.name,
    )
    if error_response:
        return WorkflowErrorResponse.model_validate(error_response)

    mesh_id = f"mesh_{uuid.uuid4().hex[:12]}"
    mesh_dir = WORKSPACE / "meshes" / mesh_id
    mesh_dir.mkdir(parents=True, exist_ok=True)

    if params.mesh_format == "su2":
        settings = GmshMeshSettings(
            domain_size=params.domain_size,
            mesh_density=params.mesh_density,
            wake_length=params.wake_length,
            surface_points=params.surface_points,
            boundary_layer_layers=params.boundary_layer_layers,
            first_cell_height=params.first_cell_height,
            growth_rate=params.growth_rate,
            target_y_plus=params.target_y_plus,
            reference_reynolds_number=params.reference_reynolds_number,
            timeout_seconds=params.gmsh_timeout_seconds,
        )
        mesh_result = generate_su2_mesh(
            geometry_file=geom_path,
            output_dir=mesh_dir,
            naca_code=validated_geom_meta.naca_code,
            chord_length=validated_geom_meta.chord_length,
            settings=settings,
        )
        if mesh_result.get("status") != "success":
            return WorkflowErrorResponse.model_validate(_without_internal_paths(mesh_result))

        result = {
            "status": "success",
            "mesh_id": mesh_id,
            "mesh_file": mesh_result["mesh_file"],
            "geometry_id": params.geometry_id,
            "geometry_file": str(geom_path),
            "naca_code": validated_geom_meta.naca_code,
            "chord_length": validated_geom_meta.chord_length,
            "domain_size": params.domain_size,
            "wake_length": params.wake_length,
            "mesh_density": params.mesh_density,
            "mesh_format": "su2",
            "mesh_generator": "gmsh",
            "surface_points": params.surface_points,
            "boundary_layer_layers": params.boundary_layer_layers,
            "first_cell_height": params.first_cell_height,
            "resolved_first_cell_height": mesh_result["resolved_first_cell_height"],
            "first_cell_height_source": mesh_result["first_cell_height_source"],
            "growth_rate": params.growth_rate,
            "target_y_plus": params.target_y_plus,
            "reference_reynolds_number": params.reference_reynolds_number,
            "total_cells": mesh_result["total_cells"],
            "solver_effective": True,
            "quality_report": (
                "Gmsh generated a real SU2 mesh with markers "
                f"{mesh_result['mesh_stats'].get('marker_tags', [])}."
            ),
            "mesh_stats": mesh_result["mesh_stats"],
            "geo_file": mesh_result["geo_file"],
            "gmsh_stdout_log": mesh_result["stdout_log"],
            "gmsh_stderr_log": mesh_result["stderr_log"],
            "gmsh_command": mesh_result["gmsh_command"],
            "note": "This mesh is intended for solver_backend='su2'.",
        }
        _add_mesh_preview(
            result,
            mesh_file=Path(mesh_result["mesh_file"]),
            geometry_file=geom_path,
        )
        write_json(mesh_metadata_path(Path(mesh_result["mesh_file"])), result)
        register_mesh(mesh_id, Path(mesh_result["mesh_file"]))
        return _public_mesh_result(result)

    cell_count = MESH_CELL_COUNTS[params.mesh_density]
    mesh_path = mesh_dir / "mesh.msh"
    mesh_path.write_text(
        "\n".join(
            [
                "# mock mesh generated by cfd-server",
                "# solver_effective=false",
                f"# naca_code={validated_geom_meta.naca_code}",
                f"# chord_length={validated_geom_meta.chord_length}",
                f"# domain_size={params.domain_size}",
                f"# wake_length={params.wake_length}",
                f"# density={params.mesh_density}",
                "",
            ]
        ),
        encoding="utf-8",
    )

    result = {
        "status": "success",
        "mesh_id": mesh_id,
        "mesh_file": str(mesh_path),
        "geometry_id": params.geometry_id,
        "geometry_file": str(geom_path),
        "naca_code": validated_geom_meta.naca_code,
        "chord_length": validated_geom_meta.chord_length,
        "domain_size": params.domain_size,
        "wake_length": params.wake_length,
        "mesh_density": params.mesh_density,
        "mesh_format": "placeholder",
        "mesh_generator": "placeholder",
        "surface_points": params.surface_points,
        "boundary_layer_layers": params.boundary_layer_layers,
        "first_cell_height": params.first_cell_height,
        "growth_rate": params.growth_rate,
        "target_y_plus": params.target_y_plus,
        "reference_reynolds_number": params.reference_reynolds_number,
        "total_cells": cell_count,
        "quality_report": f"max skewness 0.42 (mock), density={params.mesh_density}",
        "solver_effective": False,
        "note": "This is a placeholder mesh. NeuralFoil does not consume mesh files.",
    }
    _add_mesh_preview(result, mesh_file=mesh_path, geometry_file=geom_path)
    write_json(mesh_metadata_path(mesh_path), result)
    register_mesh(mesh_id, mesh_path)
    return _public_mesh_result(result)


def _run_cfd_solver(params: SolverRunParams) -> SolverResponse:
    if params.solver_backend == "su2":
        mesh_path = resolve_mesh_path(params.mesh_id, suffix=".su2")
    else:
        mesh_path = resolve_mesh_path(params.mesh_id, suffix=".msh")
        if mesh_path is None:
            mesh_path = resolve_mesh_path(params.mesh_id, suffix=".su2")
    if mesh_path is None:
        expected = ".su2" if params.solver_backend == "su2" else ".msh or .su2"
        return SolverResponse(
            status="error",
            message=f"Mesh not found: {params.mesh_id}",
            expected_mesh_suffix=expected,
            solver_backend=params.solver_backend,
            hint=(
                "Call generate_2d_mesh first, then pass its mesh_id. "
                "Do not guess filenames. Prefer run_airfoil_workflow to avoid "
                "file handoff mistakes."
            ),
        )

    mesh_meta = mesh_metadata(mesh_path)
    if mesh_meta is None:
        return SolverResponse(
            status="error",
            message=(
                "Mesh metadata not found. A mesh must have a sibling metadata JSON file "
                "or exactly one sibling NACA .dat geometry file."
            ),
        )

    validated_mesh_meta, error_response = validate_mesh_metadata(mesh_meta)
    if error_response:
        return SolverResponse.model_validate(error_response)

    reynolds_source = "input" if params.reynolds_number is not None else "computed"
    reynolds = (
        params.reynolds_number
        if params.reynolds_number is not None
        else params.velocity * validated_mesh_meta.chord_length / params.kinematic_viscosity
    )
    mach_source = "input" if params.mach is not None else "computed"
    mach_value = (
        params.mach if params.mach is not None else params.velocity / params.speed_of_sound
    )

    if params.solver_backend == "su2":
        return _submit_su2_job(
            mesh_path=mesh_path,
            mesh_meta={**mesh_meta, "mesh_id": mesh_meta.get("mesh_id", params.mesh_id)},
            naca_code=validated_mesh_meta.naca_code,
            chord_length=validated_mesh_meta.chord_length,
            velocity=params.velocity,
            angle_of_attack=params.angle_of_attack,
            reynolds=reynolds,
            reynolds_source=reynolds_source,
            mach_value=mach_value,
            mach_source=mach_source,
            kinematic_viscosity=params.kinematic_viscosity,
            speed_of_sound=params.speed_of_sound,
            max_iterations=params.max_iterations,
            turbulence_model=params.turbulence_model,
            cfl_number=params.cfl_number,
            low_mach_prec=params.low_mach_prec,
            convergence_residual=params.convergence_residual,
            su2_timeout_seconds=params.su2_timeout_seconds,
        )

    settings = NeuralFoilSettings(
        n_crit=params.n_crit,
        xtr_upper=params.xtr_upper,
        xtr_lower=params.xtr_lower,
        model_size=params.model_size,
        include_360_deg_effects=params.include_360_deg_effects,
    )

    try:
        nf_result = run_neuralfoil(
            validated_mesh_meta.naca_code,
            params.angle_of_attack,
            reynolds,
            mach_value,
            settings,
        )
    except Exception as e:
        return SolverResponse(status="error", message=f"NeuralFoil failed: {e}")

    job_id = uuid.uuid4().hex[:12]
    work_dir = WORKSPACE / f"job_{job_id}"
    work_dir.mkdir()

    cp_upper, cp_lower = extract_cp_distribution(nf_result)

    job = {
        "status": "converged",
        "is_converged": True,
        "simulation_model": "NeuralFoil surrogate",
        "solver_backend": "neuralfoil",
        "mesh_solver_effective": False,
        "cl": float(nf_result["CL"][0]),
        "cd": float(nf_result["CD"][0]),
        "cm": float(nf_result["CM"][0]),
        "cpmin": float(nf_result["Cpmin"][0]),
        "top_xtr": float(nf_result["Top_Xtr"][0]),
        "bot_xtr": float(nf_result["Bot_Xtr"][0]),
        "naca_code": validated_mesh_meta.naca_code,
        "chord_length": validated_mesh_meta.chord_length,
        "velocity": params.velocity,
        "aoa": params.angle_of_attack,
        "reynolds": reynolds,
        "reynolds_source": reynolds_source,
        "mach": mach_value,
        "mach_source": mach_source,
        "kinematic_viscosity": params.kinematic_viscosity,
        "speed_of_sound": params.speed_of_sound,
        "n_crit": params.n_crit,
        "xtr_upper": params.xtr_upper,
        "xtr_lower": params.xtr_lower,
        "model_size": params.model_size,
        "include_360_deg_effects": params.include_360_deg_effects,
        "mesh_id": mesh_meta.get("mesh_id", params.mesh_id),
        "geometry_id": mesh_meta.get("geometry_id"),
        "mesh_file": str(mesh_path),
        "source_mesh_file": str(mesh_path),
        "mesh_metadata": mesh_meta,
        "mesh_image_file": mesh_meta.get("mesh_image_file"),
        "cp_upper": cp_upper,
        "cp_lower": cp_lower,
        "work_dir": str(work_dir),
        "note": "Mesh is a workflow placeholder; NeuralFoil uses airfoil geometry and flow/transition parameters.",
    }
    store_job(job_id, job)

    return SolverResponse(
        status="converged",
        job_id=job_id,
        is_converged=True,
        simulation_model=job["simulation_model"],
        solver_backend="neuralfoil",
        mesh_solver_effective=False,
        cl=job["cl"],
        cd=job["cd"],
        cm=job["cm"],
        reynolds=reynolds,
        reynolds_source=reynolds_source,
        mach=mach_value,
        mach_source=mach_source,
        n_crit=params.n_crit,
        xtr_upper=params.xtr_upper,
        xtr_lower=params.xtr_lower,
        model_size=params.model_size,
        include_360_deg_effects=params.include_360_deg_effects,
    )


def _without_internal_paths(payload: dict) -> dict:
    public = dict(payload)
    for key in (
        "config_file",
        "geo_file",
        "gmsh_command",
        "mesh_file",
        "stderr_log",
        "stdout_log",
        "surface_file",
        "volume_file",
        "work_dir",
        "working_dir",
    ):
        public.pop(key, None)
    return public


def _update_job(job_id: str, updates: dict) -> dict:
    _, existing = resolve_job(job_id)
    job = dict(existing or {})
    job.update(updates)
    job["updated_at"] = _utc_now()
    store_job(job_id, job)
    return job


def _run_su2_job_background(
    *,
    job_id: str,
    mesh_path: Path,
    work_dir: Path,
    mach: float,
    angle_of_attack: float,
    reynolds: float,
    chord_length: float,
    max_iterations: int,
    settings: SU2Settings,
) -> None:
    _update_job(
        job_id,
        {
            "status": "running",
            "is_converged": False,
            "message": "SU2_CFD is running.",
            "started_at": _utc_now(),
        },
    )

    try:
        su2_result = run_su2_case(
            mesh_path=mesh_path,
            work_dir=work_dir,
            mach=mach,
            angle_of_attack=angle_of_attack,
            reynolds=reynolds,
            chord_length=chord_length,
            max_iterations=max_iterations,
            settings=settings,
        )
    except Exception as exc:
        _update_job(
            job_id,
            {
                "status": "failed",
                "is_converged": False,
                "message": f"SU2_CFD failed before completion: {exc}",
                "completed_at": _utc_now(),
            },
        )
        return

    if su2_result.get("status") != "converged":
        _update_job(
            job_id,
            {
                "status": "failed",
                "is_converged": False,
                "message": su2_result.get("message", "SU2_CFD did not converge."),
                "solver_error": _without_internal_paths(su2_result),
                "completed_at": _utc_now(),
            },
        )
        return

    _update_job(
        job_id,
        {
            "status": "converged",
            "is_converged": True,
            "message": "SU2_CFD completed successfully.",
            "cl": su2_result["cl"],
            "cd": su2_result["cd"],
            "cm": su2_result["cm"],
            "mesh_file": su2_result["mesh_file"],
            "su2_config_file": su2_result["config_file"],
            "su2_stdout_log": su2_result["stdout_log"],
            "su2_stderr_log": su2_result["stderr_log"],
            "su2_volume_file": su2_result.get("volume_file"),
            "su2_surface_file": su2_result.get("surface_file"),
            "completed_at": _utc_now(),
        },
    )


def _submit_su2_job(
    *,
    mesh_path: Path,
    mesh_meta: dict,
    naca_code: str,
    chord_length: float,
    velocity: float,
    angle_of_attack: float,
    reynolds: float,
    reynolds_source: str,
    mach_value: float,
    mach_source: str,
    kinematic_viscosity: float,
    speed_of_sound: float,
    max_iterations: int,
    turbulence_model: str,
    cfl_number: float,
    low_mach_prec: bool,
    convergence_residual: float,
    su2_timeout_seconds: int,
) -> SolverResponse:
    job_id = uuid.uuid4().hex[:12]
    work_dir = WORKSPACE / f"job_{job_id}"
    work_dir.mkdir(parents=True, exist_ok=True)

    job = {
        "status": "submitted",
        "is_converged": False,
        "simulation_model": "SU2",
        "solver_backend": "su2",
        "mesh_solver_effective": True,
        "message": "SU2_CFD job was submitted and will run in the background.",
        "cl": None,
        "cd": None,
        "cm": None,
        "cpmin": None,
        "top_xtr": None,
        "bot_xtr": None,
        "naca_code": naca_code,
        "chord_length": chord_length,
        "velocity": velocity,
        "aoa": angle_of_attack,
        "reynolds": reynolds,
        "reynolds_source": reynolds_source,
        "mach": mach_value,
        "mach_source": mach_source,
        "kinematic_viscosity": kinematic_viscosity,
        "speed_of_sound": speed_of_sound,
        "mesh_id": mesh_meta.get("mesh_id"),
        "geometry_id": mesh_meta.get("geometry_id"),
        "mesh_file": str(mesh_path),
        "source_mesh_file": str(mesh_path),
        "mesh_metadata": mesh_meta,
        "mesh_image_file": mesh_meta.get("mesh_image_file"),
        "work_dir": str(work_dir),
        "turbulence_model": turbulence_model,
        "cfl_number": cfl_number,
        "low_mach_prec": bool(low_mach_prec),
        "convergence_residual": convergence_residual,
        "max_iterations": max_iterations,
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
        "note": "SU2_CFD runs asynchronously. Poll check_solver_results with this job_id.",
    }
    store_job(job_id, job)

    su2_settings = SU2Settings(
        turbulence_model=turbulence_model,
        cfl_number=cfl_number,
        convergence_residual=convergence_residual,
        low_mach_prec=bool(low_mach_prec),
        timeout_seconds=su2_timeout_seconds,
    )
    _SOLVER_EXECUTOR.submit(
        _run_su2_job_background,
        job_id=job_id,
        mesh_path=mesh_path,
        work_dir=work_dir,
        mach=mach_value,
        angle_of_attack=angle_of_attack,
        reynolds=reynolds,
        chord_length=chord_length,
        max_iterations=max_iterations,
        settings=su2_settings,
    )

    return SolverResponse(
        status="submitted",
        job_id=job_id,
        is_converged=False,
        simulation_model="SU2",
        solver_backend="su2",
        mesh_solver_effective=True,
        message=job["message"],
        reynolds=reynolds,
        reynolds_source=reynolds_source,
        mach=mach_value,
        mach_source=mach_source,
        turbulence_model=turbulence_model,
        cfl_number=cfl_number,
        low_mach_prec=bool(low_mach_prec),
        convergence_residual=convergence_residual,
        next_step="Poll check_solver_results with this job_id until status is converged or failed.",
    )


def generate_airfoil_geometry(params: AirfoilGeometryParams) -> GeometryServiceResponse:
    """Generate NACA airfoil geometry from validated workflow parameters."""
    return _generate_airfoil_geometry(params)


def generate_2d_mesh(params: MeshGenerationParams) -> MeshServiceResponse:
    """Generate a 2D airfoil mesh from validated workflow parameters."""
    return _generate_2d_mesh(params)


def run_cfd_solver(params: SolverRunParams) -> SolverResponse:
    """Run a CFD backend from validated workflow parameters."""
    return _run_cfd_solver(params)


def run_airfoil_workflow(params: AirfoilWorkflowParams) -> WorkflowRunResponse:
    """Run geometry, mesh generation, and solver from validated workflow parameters."""
    geometry = _generate_airfoil_geometry(params.to_geometry_params())
    if geometry.status != "success":
        return WorkflowRunResponse(
            status="error",
            failed_step="generate_airfoil_geometry",
            geometry=geometry,
        )

    mesh = _generate_2d_mesh(params.to_mesh_params(geometry_id=geometry.geometry_id))
    if mesh.status != "success":
        return WorkflowRunResponse(
            status="error",
            failed_step="generate_2d_mesh",
            geometry=geometry,
            mesh=mesh,
        )

    solver = _run_cfd_solver(params.to_solver_params(mesh_id=mesh.mesh_id))
    if solver.status not in {"converged", "submitted", "running"}:
        return WorkflowRunResponse(
            status="error",
            failed_step="run_cfd_solver",
            geometry=geometry,
            mesh=mesh,
            solver=solver,
        )

    next_step = (
        "Poll check_solver_results with this job_id until status is converged or failed."
        if solver.status in {"submitted", "running"}
        else (
            "Call visualize_cfd_results with this job_id. Use plot_kind='dashboard' "
            "for a complete first visualization."
        )
    )
    return WorkflowRunResponse(
        status=solver.status,
        workflow="generate_airfoil_geometry -> generate_2d_mesh -> run_cfd_solver",
        job_id=solver.job_id,
        geometry_id=geometry.geometry_id,
        mesh_id=mesh.mesh_id,
        solver_backend=params.solver_backend,
        geometry=geometry,
        mesh=mesh,
        solver=solver,
        next_step=next_step,
    )


def check_solver_results(params: CheckSolverResultsParams) -> SolverResponse:
    """Check solver status and retrieve aerodynamic coefficients.

    Args:
        params: Validated solver-result lookup parameters.
            `job_id` must be the exact id returned by `run_cfd_solver`
            or `run_airfoil_workflow`.
            This is required; the server does not choose a job automatically.
    """
    resolved_job_id, job = resolve_job(params.job_id)
    if resolved_job_id is None or job is None:
        return SolverResponse(status="failed", message=f"Job not found: {params.job_id}")

    result = SolverResponse(
        job_id=resolved_job_id,
        status=job.get("status", "unknown"),
        is_converged=bool(job.get("is_converged", False)),
        simulation_model=job.get("simulation_model", "NeuralFoil surrogate"),
        solver_backend=job.get("solver_backend", "neuralfoil"),
        mesh_solver_effective=job.get("mesh_solver_effective", False),
        message=job.get("message"),
        reynolds=job.get("reynolds"),
        reynolds_source=job.get("reynolds_source", "computed"),
        mach=job.get("mach"),
        mach_source=job.get("mach_source", "computed"),
        n_crit=job.get("n_crit", DEFAULT_N_CRIT),
        xtr_upper=job.get("xtr_upper", DEFAULT_XTR_UPPER),
        xtr_lower=job.get("xtr_lower", DEFAULT_XTR_LOWER),
        model_size=job.get("model_size", DEFAULT_MODEL_SIZE),
        include_360_deg_effects=job.get(
            "include_360_deg_effects",
            DEFAULT_INCLUDE_360_DEG_EFFECTS,
        ),
        turbulence_model=job.get("turbulence_model"),
        cfl_number=job.get("cfl_number"),
        low_mach_prec=job.get("low_mach_prec"),
        convergence_residual=job.get("convergence_residual"),
        created_at=job.get("created_at"),
        started_at=job.get("started_at"),
        completed_at=job.get("completed_at"),
        updated_at=job.get("updated_at"),
        note=job.get("note"),
        solver_error=job.get("solver_error") if job.get("status") == "failed" else None,
        next_step=(
            "Poll this endpoint again while status is submitted or running."
            if job.get("status") in {"submitted", "running"}
            else None
        ),
        cl=job.get("cl"),
        cd=job.get("cd"),
        cm=job.get("cm"),
        cpmin=job.get("cpmin"),
        transition_top_x_over_c=job.get("top_xtr"),
        transition_bot_x_over_c=job.get("bot_xtr"),
    )
    return result
