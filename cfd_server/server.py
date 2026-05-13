"""
CFD MCP Server - NeuralFoil-backed PoC.

Tools:
  1. generate_airfoil_geometry
  2. generate_2d_mesh         (placeholder or Gmsh-generated SU2 mesh)
  3. run_cfd_solver
  4. check_solver_results
  5. visualize_cfd_results
  6. run_airfoil_workflow     (one-shot geometry -> mesh -> solver workflow)
"""

from __future__ import annotations

import base64
import uuid
from pathlib import Path
from typing import Literal

import aerosandbox as asb
from pydantic import BaseModel

from mcp.server.fastmcp import FastMCP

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
    SPEED_OF_SOUND,
    SOLVER_BACKENDS,
    WORKSPACE,
)
from cfd_server.mesh.gmsh import GmshMeshSettings, generate_su2_mesh
from cfd_server.solvers.neuralfoil import (
    NeuralFoilSettings,
    extract_cp_distribution,
    run_neuralfoil,
)
from cfd_server.visualization.plotting import (
    encode_image_bytes,
    render_visualization,
    stitch_png_images,
)
from cfd_server.visualization.mesh import render_mesh_preview
from cfd_server.core.storage import (
    geometry_metadata,
    mesh_metadata,
    mesh_metadata_path,
    resolve_in_workspace,
    resolve_job,
    store_job,
    write_json,
)
from cfd_server.solvers.su2 import SU2Settings, run_su2_case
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

mcp = FastMCP("cfd-server", host="0.0.0.0", port=8765)


class VisualizationImage(BaseModel):
    type: Literal["image"] = "image"
    data: str
    mimeType: str


class VisualizationResponse(BaseModel):
    summary: str
    images: list[VisualizationImage]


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


def _resolve_mesh_path_from_job(job: dict) -> Path | None:
    mesh_file = str(job.get("source_mesh_file") or job.get("mesh_file") or "")
    suffix = Path(mesh_file).suffix
    if suffix:
        mesh_path = resolve_in_workspace(mesh_file, suffix=suffix)
        if mesh_path is not None:
            return mesh_path
    for candidate_suffix in (".su2", ".msh"):
        mesh_path = resolve_in_workspace(mesh_file, suffix=candidate_suffix)
        if mesh_path is not None:
            return mesh_path
    return None


def _mesh_preview_bytes_from_job(job: dict) -> bytes:
    mesh_path = _resolve_mesh_path_from_job(job)
    if mesh_path is None:
        raise FileNotFoundError(f"Mesh not found for job: {job.get('mesh_file')}")

    meta = job.get("mesh_metadata")
    if not isinstance(meta, dict):
        meta = mesh_metadata(mesh_path) or {}

    image_file = str(job.get("mesh_image_file") or meta.get("mesh_image_file") or "")
    image_path = resolve_in_workspace(image_file, suffix=".png") if image_file else None
    if image_path is not None:
        return image_path.read_bytes()

    mesh_format = str(meta.get("mesh_format") or mesh_path.suffix.lstrip(".") or "")
    if mesh_format == "msh":
        mesh_format = "placeholder"

    geometry_file = str(meta.get("geometry_file") or "")
    geometry_path = resolve_in_workspace(geometry_file, suffix=".dat")
    if geometry_path is None and mesh_format != "su2":
        raise FileNotFoundError(
            "Mesh preview image is missing and geometry metadata is unavailable."
        )

    output_path = mesh_path.with_suffix(".png")
    render_mesh_preview(
        mesh_file=mesh_path,
        geometry_file=geometry_path or mesh_path,
        output_file=output_path,
        naca_code=str(meta.get("naca_code") or job.get("naca_code")),
        chord_length=float(meta.get("chord_length") or job.get("chord_length", 1.0)),
        domain_size=float(meta.get("domain_size") or 15.0),
        mesh_density=str(meta.get("mesh_density") or "unknown"),
        mesh_format=mesh_format,
    )
    return output_path.read_bytes()


def _image_payload(png_bytes: bytes, mime_type: str = "image/png") -> VisualizationImage:
    return VisualizationImage(
        data=base64.b64encode(png_bytes).decode("ascii"),
        mimeType=mime_type,
    )


def _visualization_response(
    summary: str,
    image_bytes_list: list[bytes] | None = None,
    mime_type: str = "image/png",
) -> VisualizationResponse:
    return VisualizationResponse(
        summary=summary,
        images=[_image_payload(png_bytes, mime_type=mime_type) for png_bytes in image_bytes_list or []],
    )


@mcp.tool()
def generate_airfoil_geometry(
    naca_code: str,
    chord_length: float = 1.0,
    n_points_per_side: int = 200,
    normalize_geometry: bool = True,
) -> dict:
    """Generate NACA 4- or 5-digit airfoil 2D coordinates and save to a .dat file.

    Args:
        naca_code: Supported NACA 4- or 5-digit code, e.g. "0012", "2412",
            or "23012". NACA 6-series codes are not supported yet.
        chord_length: Chord length in meters.
        n_points_per_side: Repaneled point count per surface.
        normalize_geometry: Normalize airfoil before scaling to chord_length.
    """
    naca_code, validation_error = normalize_naca_code(naca_code)
    if validation_error:
        return error(validation_error)

    chord_length, validation_error = positive_float(chord_length, "chord_length")
    if validation_error:
        return error(validation_error)

    n_points_per_side, validation_error = int_in_range(
        n_points_per_side,
        "n_points_per_side",
        min_value=20,
        max_value=1000,
    )
    if validation_error:
        return error(validation_error)

    try:
        af = asb.Airfoil(name=f"naca{naca_code}")
        if af.coordinates is None:
            return error(
                f"NACA {naca_code} is not available from the current geometry backend.",
                hint=(
                    "Use a supported 4/5-digit code such as '0012', '2412', "
                    "or '23012'. NACA 6-series geometry is not supported yet."
                ),
            )
        if normalize_geometry:
            af = af.normalize()
        af = af.repanel(n_points_per_side=n_points_per_side)
        coords = af.coordinates * chord_length

        out_dir = WORKSPACE / f"geom_{naca_code}_{uuid.uuid4().hex[:6]}"
        out_dir.mkdir()
        dat_path = out_dir / f"naca{naca_code}.dat"
        with open(dat_path, "w", encoding="utf-8") as f:
            f.write(f"NACA {naca_code} chord={chord_length}\n")
            for x, y in coords:
                f.write(f"{x:.6f} {y:.6f}\n")

        result = {
            "status": "success",
            "file_path": str(dat_path),
            "naca_code": naca_code,
            "chord_length": chord_length,
            "n_points": len(coords),
            "n_points_per_side": n_points_per_side,
            "normalized": bool(normalize_geometry),
        }
        write_json(out_dir / "geometry.json", result)
        return result
    except Exception as e:
        return error(str(e))


@mcp.tool()
def generate_2d_mesh(
    geometry_file: str,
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
) -> dict:
    """Generate a 2D airfoil mesh.

    Args:
        geometry_file: Path or filename of a generated airfoil `.dat` geometry file
            inside the jobs workspace. Use the exact `file_path` returned by
            `generate_airfoil_geometry`.
        domain_size: Farfield radius in chord lengths. Used by the Gmsh/SU2 mesh.
        mesh_density: Mesh resolution preset. `coarse` is fastest; `fine` is largest.
        mesh_format: `placeholder` writes a workflow placeholder for NeuralFoil;
            `su2` runs Gmsh and writes a real `.su2` mesh for SU2.
        wake_length: Downstream/wake domain length scale in chord lengths. The current
            Gmsh generator uses this to size the farfield radius conservatively.
        surface_points: Maximum airfoil coordinate points used for the Gmsh spline.
        boundary_layer_layers: Number of Gmsh boundary-layer layers. Use `0` to disable
            boundary-layer extrusion for a robust Euler smoke-test mesh.
        first_cell_height: Explicit first boundary-layer cell height in meters. If set,
            this overrides `target_y_plus`.
        growth_rate: Boundary-layer height growth ratio between adjacent layers.
        target_y_plus: Desired first-cell y+ for Gmsh boundary-layer sizing. Requires
            `reference_reynolds_number` when `first_cell_height` is not supplied.
        reference_reynolds_number: Chord Reynolds number used to estimate first-cell
            height from `target_y_plus`.
        gmsh_timeout_seconds: Wall-clock timeout for the Gmsh command.
    """
    geom_path = resolve_in_workspace(geometry_file, suffix=".dat")
    if geom_path is None:
        return error(
            f"Geometry not found in workspace: {geometry_file}",
            hint=(
                "Call generate_airfoil_geometry first, then pass its file_path. "
                "Do not guess filenames. For OpenWebUI agents, prefer "
                "run_airfoil_workflow to avoid file handoff mistakes."
            ),
        )

    domain_size, validation_error = positive_float(domain_size, "domain_size")
    if validation_error:
        return error(validation_error)

    wake_length, validation_error = positive_float(wake_length, "wake_length")
    if validation_error:
        return error(validation_error)

    surface_points, validation_error = int_in_range(
        surface_points,
        "surface_points",
        min_value=20,
        max_value=5000,
    )
    if validation_error:
        return error(validation_error)

    boundary_layer_layers, validation_error = int_in_range(
        boundary_layer_layers,
        "boundary_layer_layers",
        min_value=0,
        max_value=500,
    )
    if validation_error:
        return error(validation_error)

    first_cell_height, validation_error = optional_positive_float(
        first_cell_height,
        "first_cell_height",
    )
    if validation_error:
        return error(validation_error)

    growth_rate, validation_error = finite_float(
        growth_rate,
        "growth_rate",
        min_value=1.0,
        min_inclusive=False,
    )
    if validation_error:
        return error(validation_error)

    target_y_plus, validation_error = optional_positive_float(
        target_y_plus,
        "target_y_plus",
    )
    if validation_error:
        return error(validation_error)

    reference_reynolds_number, validation_error = optional_positive_float(
        reference_reynolds_number,
        "reference_reynolds_number",
    )
    if validation_error:
        return error(validation_error)

    if mesh_density not in MESH_CELL_COUNTS:
        return error(f"mesh_density must be one of: {', '.join(MESH_CELL_COUNTS)}.")

    mesh_format, validation_error = member(mesh_format, "mesh_format", MESH_FORMATS)
    if validation_error:
        return error(validation_error)

    gmsh_timeout_seconds, validation_error = positive_int(
        gmsh_timeout_seconds,
        "gmsh_timeout_seconds",
    )
    if validation_error:
        return error(validation_error)

    geom_meta = geometry_metadata(geom_path)
    naca_code, validation_error = normalize_naca_code(geom_meta.get("naca_code", ""))
    if validation_error:
        return error(f"Could not infer a valid NACA code from {geom_path.name}.")

    chord_length, validation_error = positive_float(
        geom_meta.get("chord_length", 1.0),
        "chord_length",
    )
    if validation_error:
        return error(f"Invalid geometry metadata: {validation_error}")

    if mesh_format == "su2":
        if (
            boundary_layer_layers > 0
            and target_y_plus is not None
            and first_cell_height is None
            and reference_reynolds_number is None
        ):
            return error(
                "target_y_plus requires reference_reynolds_number when "
                "first_cell_height is not provided for a Gmsh boundary-layer mesh."
            )

        settings = GmshMeshSettings(
            domain_size=domain_size,
            mesh_density=mesh_density,
            wake_length=wake_length,
            surface_points=surface_points,
            boundary_layer_layers=boundary_layer_layers,
            first_cell_height=first_cell_height,
            growth_rate=growth_rate,
            target_y_plus=target_y_plus,
            reference_reynolds_number=reference_reynolds_number,
            timeout_seconds=gmsh_timeout_seconds,
        )
        mesh_result = generate_su2_mesh(
            geometry_file=geom_path,
            output_dir=geom_path.parent,
            naca_code=naca_code,
            chord_length=chord_length,
            settings=settings,
        )
        if mesh_result.get("status") != "success":
            return mesh_result

        result = {
            "status": "success",
            "mesh_file": mesh_result["mesh_file"],
            "geometry_file": str(geom_path),
            "naca_code": naca_code,
            "chord_length": chord_length,
            "domain_size": domain_size,
            "wake_length": wake_length,
            "mesh_density": mesh_density,
            "mesh_format": "su2",
            "mesh_generator": "gmsh",
            "surface_points": surface_points,
            "boundary_layer_layers": boundary_layer_layers,
            "first_cell_height": first_cell_height,
            "resolved_first_cell_height": mesh_result["resolved_first_cell_height"],
            "first_cell_height_source": mesh_result["first_cell_height_source"],
            "growth_rate": growth_rate,
            "target_y_plus": target_y_plus,
            "reference_reynolds_number": reference_reynolds_number,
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
        return result

    cell_count = MESH_CELL_COUNTS[mesh_density]
    mesh_path = geom_path.parent / f"mesh_{mesh_density}.msh"
    mesh_path.write_text(
        "\n".join(
            [
                "# mock mesh generated by mcp-server-for-cfd",
                "# solver_effective=false",
                f"# naca_code={naca_code}",
                f"# chord_length={chord_length}",
                f"# domain_size={domain_size}",
                f"# wake_length={wake_length}",
                f"# density={mesh_density}",
                "",
            ]
        ),
        encoding="utf-8",
    )

    result = {
        "status": "success",
        "mesh_file": str(mesh_path),
        "geometry_file": str(geom_path),
        "naca_code": naca_code,
        "chord_length": chord_length,
        "domain_size": domain_size,
        "wake_length": wake_length,
        "mesh_density": mesh_density,
        "mesh_format": "placeholder",
        "mesh_generator": "placeholder",
        "surface_points": surface_points,
        "boundary_layer_layers": boundary_layer_layers,
        "first_cell_height": first_cell_height,
        "growth_rate": growth_rate,
        "target_y_plus": target_y_plus,
        "reference_reynolds_number": reference_reynolds_number,
        "total_cells": cell_count,
        "quality_report": f"max skewness 0.42 (mock), density={mesh_density}",
        "solver_effective": False,
        "note": "This is a placeholder mesh. NeuralFoil does not consume mesh files.",
    }
    _add_mesh_preview(result, mesh_file=mesh_path, geometry_file=geom_path)
    write_json(mesh_metadata_path(mesh_path), result)
    return result


@mcp.tool()
def run_cfd_solver(
    mesh_file: str,
    velocity: float,
    angle_of_attack: float,
    max_iterations: int = 1000,
    solver_backend: Literal["neuralfoil", "su2"] = "neuralfoil",
    reynolds_number: float | None = None,
    mach: float | None = None,
    kinematic_viscosity: float = AIR_KINEMATIC_VISCOSITY,
    speed_of_sound: float = SPEED_OF_SOUND,
    n_crit: float = DEFAULT_N_CRIT,
    xtr_upper: float = DEFAULT_XTR_UPPER,
    xtr_lower: float = DEFAULT_XTR_LOWER,
    model_size: Literal[
        "xxsmall",
        "xsmall",
        "small",
        "medium",
        "large",
        "xlarge",
    ] = DEFAULT_MODEL_SIZE,
    include_360_deg_effects: bool = DEFAULT_INCLUDE_360_DEG_EFFECTS,
    turbulence_model: Literal["EULER", "NAVIER_STOKES", "RANS"] = "RANS",
    cfl_number: float = 5.0,
    low_mach_prec: bool = False,
    convergence_residual: float = -6.0,
    su2_timeout_seconds: int = 900,
) -> dict:
    """Run a CFD backend.

    Args:
        mesh_file: Path or filename of a mesh in the jobs workspace. Use `.msh`
            placeholder meshes for NeuralFoil and `.su2` meshes for SU2. Use the
            exact `mesh_file` returned by `generate_2d_mesh`.
        velocity: Free-stream velocity in m/s.
        angle_of_attack: Angle of attack in degrees.
        max_iterations: Solver iteration limit. For SU2 this maps to `ITER`.
        solver_backend: `neuralfoil` runs the fast surrogate; `su2` runs `SU2_CFD`
            and requires a real `.su2` mesh.
        reynolds_number: Optional chord Reynolds number override. If omitted, it is
            computed from velocity, chord length, and `kinematic_viscosity`.
        mach: Optional Mach number override. If omitted, it is computed from velocity
            and `speed_of_sound`.
        kinematic_viscosity: Fluid kinematic viscosity in m^2/s, used only when
            `reynolds_number` is omitted.
        speed_of_sound: Speed of sound in m/s, used only when `mach` is omitted.
        n_crit: NeuralFoil transition amplification factor. Ignored by SU2.
        xtr_upper: NeuralFoil forced upper-surface transition location, x/c in [0, 1].
            Ignored by SU2.
        xtr_lower: NeuralFoil forced lower-surface transition location, x/c in [0, 1].
            Ignored by SU2.
        model_size: NeuralFoil model size. Ignored by SU2.
        include_360_deg_effects: Include NeuralFoil 360-degree extrapolation effects.
            Ignored by SU2.
        turbulence_model: SU2 solver family: `EULER`, `NAVIER_STOKES`, or `RANS`.
            Ignored by NeuralFoil.
        cfl_number: SU2 CFL number. Ignored by NeuralFoil.
        low_mach_prec: Enable SU2 low-Mach preconditioning (`LOW_MACH_PREC=YES`).
            Ignored by NeuralFoil.
        convergence_residual: SU2 minimum residual target, e.g. -6.
            Ignored by NeuralFoil.
        su2_timeout_seconds: Wall-clock timeout for `SU2_CFD`. Ignored by NeuralFoil.
    """
    solver_backend, validation_error = member(
        solver_backend,
        "solver_backend",
        SOLVER_BACKENDS,
    )
    if validation_error:
        return error(validation_error)

    if solver_backend == "su2":
        mesh_path = resolve_in_workspace(mesh_file, suffix=".su2")
    else:
        mesh_path = resolve_in_workspace(mesh_file, suffix=".msh")
        if mesh_path is None:
            mesh_path = resolve_in_workspace(mesh_file, suffix=".su2")
    if mesh_path is None:
        expected = ".su2" if solver_backend == "su2" else ".msh or .su2"
        return error(
            f"Mesh not found in workspace: {mesh_file}",
            expected_mesh_suffix=expected,
            solver_backend=solver_backend,
            hint=(
                "Call generate_2d_mesh first, then pass its mesh_file. "
                "Do not guess filenames. For OpenWebUI agents, prefer "
                "run_airfoil_workflow to avoid file handoff mistakes."
            ),
        )

    velocity, validation_error = positive_float(velocity, "velocity")
    if validation_error:
        return error(validation_error)

    angle_of_attack, validation_error = finite_float(
        angle_of_attack,
        "angle_of_attack",
    )
    if validation_error:
        return error(validation_error)

    _, validation_error = positive_int(max_iterations, "max_iterations")
    if validation_error:
        return error(validation_error)

    turbulence_model, validation_error = member(
        turbulence_model,
        "turbulence_model",
        {"euler", "navier_stokes", "rans"},
    )
    if validation_error:
        return error(validation_error)
    turbulence_model = turbulence_model.upper()

    cfl_number, validation_error = positive_float(cfl_number, "cfl_number")
    if validation_error:
        return error(validation_error)

    convergence_residual, validation_error = finite_float(
        convergence_residual,
        "convergence_residual",
    )
    if validation_error:
        return error(validation_error)

    su2_timeout_seconds, validation_error = positive_int(
        su2_timeout_seconds,
        "su2_timeout_seconds",
    )
    if validation_error:
        return error(validation_error)

    reynolds_number, validation_error = optional_positive_float(
        reynolds_number,
        "reynolds_number",
    )
    if validation_error:
        return error(validation_error)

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
            return error(validation_error)

    kinematic_viscosity, validation_error = positive_float(
        kinematic_viscosity,
        "kinematic_viscosity",
    )
    if validation_error:
        return error(validation_error)

    speed_of_sound, validation_error = positive_float(speed_of_sound, "speed_of_sound")
    if validation_error:
        return error(validation_error)

    n_crit, validation_error = positive_float(n_crit, "n_crit")
    if validation_error:
        return error(validation_error)

    xtr_upper, validation_error = fraction(xtr_upper, "xtr_upper")
    if validation_error:
        return error(validation_error)

    xtr_lower, validation_error = fraction(xtr_lower, "xtr_lower")
    if validation_error:
        return error(validation_error)

    model_size, validation_error = member(model_size, "model_size", MODEL_SIZES)
    if validation_error:
        return error(validation_error)

    mesh_meta = mesh_metadata(mesh_path)
    if mesh_meta is None:
        return error(
            "Mesh metadata not found. A mesh must have a sibling metadata JSON file "
            "or exactly one sibling NACA .dat geometry file."
        )

    naca_code, validation_error = normalize_naca_code(mesh_meta.get("naca_code", ""))
    if validation_error:
        return error("Mesh metadata does not contain a valid NACA code.")

    chord_length, validation_error = positive_float(
        mesh_meta.get("chord_length", 1.0),
        "chord_length",
    )
    if validation_error:
        return error(f"Invalid mesh metadata: {validation_error}")

    reynolds_source = "input" if reynolds_number is not None else "computed"
    reynolds = (
        reynolds_number
        if reynolds_number is not None
        else velocity * chord_length / kinematic_viscosity
    )
    mach_source = "input" if mach is not None else "computed"
    mach_value = mach if mach is not None else velocity / speed_of_sound
    if solver_backend == "neuralfoil" and mach_value >= MAX_SURROGATE_MACH:
        return error(
            "Mach is outside this NeuralFoil PoC's supported range: "
            f"Mach must be < {MAX_SURROGATE_MACH:.1f} (got {mach_value:.3f})."
        )

    if solver_backend == "su2":
        job_id = uuid.uuid4().hex[:12]
        work_dir = WORKSPACE / f"job_{job_id}"
        su2_settings = SU2Settings(
            turbulence_model=turbulence_model,
            cfl_number=cfl_number,
            convergence_residual=convergence_residual,
            low_mach_prec=bool(low_mach_prec),
            timeout_seconds=su2_timeout_seconds,
        )
        su2_result = run_su2_case(
            mesh_path=mesh_path,
            work_dir=work_dir,
            mach=mach_value,
            angle_of_attack=angle_of_attack,
            reynolds=reynolds,
            chord_length=chord_length,
            max_iterations=max_iterations,
            settings=su2_settings,
        )
        if su2_result.get("status") != "converged":
            return su2_result

        job = {
            "status": "converged",
            "is_converged": True,
            "simulation_model": "SU2",
            "solver_backend": "su2",
            "mesh_solver_effective": True,
            "cl": su2_result["cl"],
            "cd": su2_result["cd"],
            "cm": su2_result["cm"],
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
            "mesh_file": su2_result["mesh_file"],
            "source_mesh_file": str(mesh_path),
            "mesh_metadata": mesh_meta,
            "mesh_image_file": mesh_meta.get("mesh_image_file"),
            "work_dir": su2_result["working_dir"],
            "su2_config_file": su2_result["config_file"],
            "su2_stdout_log": su2_result["stdout_log"],
            "su2_stderr_log": su2_result["stderr_log"],
            "su2_volume_file": su2_result.get("volume_file"),
            "su2_surface_file": su2_result.get("surface_file"),
            "turbulence_model": turbulence_model,
            "cfl_number": cfl_number,
            "low_mach_prec": bool(low_mach_prec),
            "convergence_residual": convergence_residual,
            "max_iterations": max_iterations,
            "note": "SU2_CFD was used with a real SU2 mesh file.",
        }
        store_job(job_id, job)
        return {
            "status": "converged",
            "job_id": job_id,
            "is_converged": True,
            "working_dir": su2_result["working_dir"],
            "simulation_model": "SU2",
            "solver_backend": "su2",
            "mesh_solver_effective": True,
            "cl": job["cl"],
            "cd": job["cd"],
            "cm": job["cm"],
            "reynolds": reynolds,
            "reynolds_source": reynolds_source,
            "mach": mach_value,
            "mach_source": mach_source,
            "turbulence_model": turbulence_model,
            "cfl_number": cfl_number,
            "low_mach_prec": bool(low_mach_prec),
            "convergence_residual": convergence_residual,
            "su2_config_file": su2_result["config_file"],
            "su2_volume_file": su2_result.get("volume_file"),
            "su2_surface_file": su2_result.get("surface_file"),
        }

    settings = NeuralFoilSettings(
        n_crit=n_crit,
        xtr_upper=xtr_upper,
        xtr_lower=xtr_lower,
        model_size=model_size,
        include_360_deg_effects=bool(include_360_deg_effects),
    )

    try:
        nf_result = run_neuralfoil(
            naca_code,
            angle_of_attack,
            reynolds,
            mach_value,
            settings,
        )
    except Exception as e:
        return error(f"NeuralFoil failed: {e}")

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
        "n_crit": n_crit,
        "xtr_upper": xtr_upper,
        "xtr_lower": xtr_lower,
        "model_size": model_size,
        "include_360_deg_effects": bool(include_360_deg_effects),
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

    return {
        "status": "converged",
        "job_id": job_id,
        "is_converged": True,
        "working_dir": str(work_dir),
        "simulation_model": job["simulation_model"],
        "solver_backend": "neuralfoil",
        "mesh_solver_effective": False,
        "cl": job["cl"],
        "cd": job["cd"],
        "cm": job["cm"],
        "reynolds": reynolds,
        "reynolds_source": reynolds_source,
        "mach": mach_value,
        "mach_source": mach_source,
        "n_crit": n_crit,
        "xtr_upper": xtr_upper,
        "xtr_lower": xtr_lower,
        "model_size": model_size,
        "include_360_deg_effects": bool(include_360_deg_effects),
    }


@mcp.tool()
def run_airfoil_workflow(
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
) -> dict:
    """Run geometry, mesh generation, and solver as one atomic MCP workflow.

    Use this from OpenWebUI agents when possible. It avoids the common failure
    mode where an agent invents or reuses a stale `geometry_file` or `mesh_file`
    between separate tool calls.

    Args:
        naca_code: Supported NACA 4- or 5-digit code, e.g. `0012`, `2412`,
            or `23012`. NACA 6-series codes are not supported yet.
        velocity: Free-stream velocity in m/s.
        angle_of_attack: Angle of attack in degrees.
        chord_length: Chord length in meters.
        n_points_per_side: Repaneled airfoil point count per surface.
        normalize_geometry: Normalize the generated airfoil before scaling.
        mesh_density: Mesh resolution preset.
        mesh_format: `placeholder` for NeuralFoil or `su2` for Gmsh/SU2. If
            `solver_backend="su2"`, this workflow automatically uses `su2`.
        domain_size: Farfield radius in chord lengths for Gmsh/SU2 meshes.
        wake_length: Wake/domain length scale in chord lengths for Gmsh/SU2 meshes.
        surface_points: Maximum airfoil coordinate points used by Gmsh.
        boundary_layer_layers: Number of Gmsh boundary-layer layers. Use `0` for
            robust Euler smoke tests.
        first_cell_height: Explicit first boundary-layer cell height in meters.
        growth_rate: Boundary-layer growth ratio.
        target_y_plus: Desired first-cell y+ when estimating first-cell height.
        reference_reynolds_number: Reynolds number used with `target_y_plus`.
        gmsh_timeout_seconds: Timeout for Gmsh.
        solver_backend: `neuralfoil` or `su2`.
        reynolds_number: Optional direct Reynolds number override.
        mach: Optional direct Mach number override.
        max_iterations: Solver iteration limit.
        turbulence_model: SU2 solver family.
        cfl_number: SU2 CFL number.
        low_mach_prec: Enable SU2 low-Mach preconditioning (`LOW_MACH_PREC=YES`).
        convergence_residual: SU2 convergence residual target.
        su2_timeout_seconds: Timeout for `SU2_CFD`.
    """
    solver_backend, validation_error = member(
        solver_backend,
        "solver_backend",
        SOLVER_BACKENDS,
    )
    if validation_error:
        return error(validation_error)

    mesh_format, validation_error = member(mesh_format, "mesh_format", MESH_FORMATS)
    if validation_error:
        return error(validation_error)

    if solver_backend == "su2" and mesh_format == "placeholder":
        mesh_format = "su2"

    geometry = generate_airfoil_geometry(
        naca_code=naca_code,
        chord_length=chord_length,
        n_points_per_side=n_points_per_side,
        normalize_geometry=normalize_geometry,
    )
    if geometry.get("status") != "success":
        return {
            "status": "error",
            "failed_step": "generate_airfoil_geometry",
            "geometry": geometry,
        }

    mesh = generate_2d_mesh(
        geometry_file=geometry["file_path"],
        domain_size=domain_size,
        mesh_density=mesh_density,
        mesh_format=mesh_format,
        wake_length=wake_length,
        surface_points=surface_points,
        boundary_layer_layers=boundary_layer_layers,
        first_cell_height=first_cell_height,
        growth_rate=growth_rate,
        target_y_plus=target_y_plus,
        reference_reynolds_number=reference_reynolds_number,
        gmsh_timeout_seconds=gmsh_timeout_seconds,
    )
    if mesh.get("status") != "success":
        return {
            "status": "error",
            "failed_step": "generate_2d_mesh",
            "geometry": geometry,
            "mesh": mesh,
        }

    solver = run_cfd_solver(
        mesh_file=mesh["mesh_file"],
        velocity=velocity,
        angle_of_attack=angle_of_attack,
        max_iterations=max_iterations,
        solver_backend=solver_backend,
        reynolds_number=reynolds_number,
        mach=mach,
        turbulence_model=turbulence_model,
        cfl_number=cfl_number,
        low_mach_prec=low_mach_prec,
        convergence_residual=convergence_residual,
        su2_timeout_seconds=su2_timeout_seconds,
    )
    if solver.get("status") != "converged":
        return {
            "status": "error",
            "failed_step": "run_cfd_solver",
            "geometry": geometry,
            "mesh": mesh,
            "solver": solver,
        }

    return {
        "status": "converged",
        "workflow": "generate_airfoil_geometry -> generate_2d_mesh -> run_cfd_solver",
        "job_id": solver["job_id"],
        "geometry_file": geometry["file_path"],
        "mesh_file": mesh["mesh_file"],
        "working_dir": solver["working_dir"],
        "solver_backend": solver_backend,
        "geometry": geometry,
        "mesh": mesh,
        "solver": solver,
        "next_step": (
            "Call visualize_cfd_results with this job_id. Use plot_kind='dashboard' "
            "for a complete first visualization."
        ),
    }


@mcp.tool()
def check_solver_results(job_id: str = "") -> dict:
    """Check solver status and retrieve aerodynamic coefficients.

    Args:
        job_id: Exact job id returned by `run_cfd_solver` or `run_airfoil_workflow`.
            This is required; the server does not choose a job automatically.
    """
    if not str(job_id).strip():
        return {
            "status": "failed",
            "message": "job_id is required. Pass the exact job_id returned by run_cfd_solver or run_airfoil_workflow.",
        }

    resolved_job_id, job = resolve_job(job_id)
    if resolved_job_id is None or job is None:
        return {
            "status": "failed",
            "message": f"Job not found: {job_id}",
        }

    return {
        "job_id": resolved_job_id,
        "status": job["status"],
        "is_converged": job["is_converged"],
        "simulation_model": job.get("simulation_model", "NeuralFoil surrogate"),
        "solver_backend": job.get("solver_backend", "neuralfoil"),
        "mesh_solver_effective": job.get("mesh_solver_effective", False),
        "cl": job["cl"],
        "cd": job["cd"],
        "cm": job["cm"],
        "cpmin": job["cpmin"],
        "transition_top_x_over_c": job["top_xtr"],
        "transition_bot_x_over_c": job["bot_xtr"],
        "reynolds": job["reynolds"],
        "reynolds_source": job.get("reynolds_source", "computed"),
        "mach": job["mach"],
        "mach_source": job.get("mach_source", "computed"),
        "n_crit": job.get("n_crit", DEFAULT_N_CRIT),
        "xtr_upper": job.get("xtr_upper", DEFAULT_XTR_UPPER),
        "xtr_lower": job.get("xtr_lower", DEFAULT_XTR_LOWER),
        "model_size": job.get("model_size", DEFAULT_MODEL_SIZE),
        "include_360_deg_effects": job.get(
            "include_360_deg_effects",
            DEFAULT_INCLUDE_360_DEG_EFFECTS,
        ),
        "turbulence_model": job.get("turbulence_model"),
        "cfl_number": job.get("cfl_number"),
        "convergence_residual": job.get("convergence_residual"),
        "note": job.get("note"),
    }


@mcp.tool()
def visualize_cfd_results(
    job_id: str = "",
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
    ] = "dashboard",
    alpha_min: float = -10.0,
    alpha_max: float = 20.0,
    alpha_points: int = 31,
    image_format: Literal["png", "jpeg"] = "jpeg",
) -> VisualizationResponse:
    """Render visualization for a CFD job.

    Args:
        job_id: Exact job_id from `run_cfd_solver` or `run_airfoil_workflow`.
            This is required; the server does not choose a job automatically.
        plot_kind: Plot to render. NeuralFoil supports `summary`, `cp`, `polar`,
            `drag_polar`, `mesh`, and `dashboard`. SU2 supports `summary`, `cp`,
            `field`, `mach`, `pressure`, `mesh`, and `dashboard`; SU2 polar
            sweeps are not implemented.
        alpha_min: Polar sweep minimum angle in degrees. Used only by NeuralFoil
            `polar`, `drag_polar`, and `dashboard`.
        alpha_max: Polar sweep maximum angle in degrees. Used only by NeuralFoil
            `polar`, `drag_polar`, and `dashboard`.
        alpha_points: Number of NeuralFoil polar sweep samples.
        image_format: Output image format. `jpeg` is smaller; `png` is sharper for
            line art and labels.
    """
    valid_plot_kinds = {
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
    if plot_kind not in valid_plot_kinds:
        allowed = ", ".join(sorted(valid_plot_kinds))
        return _visualization_response(
            f"Error: plot_kind must be one of: {allowed}.",
        )

    alpha_min, validation_error = finite_float(alpha_min, "alpha_min")
    if validation_error:
        return _visualization_response(f"Error: {validation_error}")

    alpha_max, validation_error = finite_float(alpha_max, "alpha_max")
    if validation_error:
        return _visualization_response(f"Error: {validation_error}")

    if alpha_max <= alpha_min:
        return _visualization_response("Error: alpha_max must be greater than alpha_min.")

    alpha_points, validation_error = int_in_range(
        alpha_points,
        "alpha_points",
        min_value=2,
        max_value=361,
    )
    if validation_error:
        return _visualization_response(f"Error: {validation_error}")

    image_format, validation_error = member(
        image_format,
        "image_format",
        {"png", "jpeg"},
    )
    if validation_error:
        return _visualization_response(f"Error: {validation_error}")

    if not str(job_id).strip():
        return _visualization_response(
            "Error: job_id is required. Pass the exact job_id returned by "
            "run_cfd_solver or run_airfoil_workflow."
        )

    resolved_job_id, job = resolve_job(job_id)
    if resolved_job_id is None or job is None:
        return _visualization_response(f"Error: job not found: {job_id}.")

    if job.get("solver_backend") == "su2" and plot_kind in {"polar", "drag_polar"}:
        return _visualization_response(
            "Error: SU2 visualization does not run polar sweeps yet. "
            "Use plot_kind='cp', 'field', 'mach', 'pressure', 'mesh', 'dashboard', "
            "or 'summary'."
        )

    if job.get("solver_backend") != "su2" and plot_kind in {"field", "mach", "pressure"}:
        return _visualization_response(
            "Error: field, mach, and pressure plots require SU2 volume output. "
            "Use plot_kind='cp', 'polar', 'drag_polar', 'mesh', 'dashboard', "
            "or 'summary' for NeuralFoil jobs."
        )

    if plot_kind == "mesh":
        try:
            mesh_png_bytes = _mesh_preview_bytes_from_job(job)
            mesh_bytes, mime_type = encode_image_bytes(
                mesh_png_bytes,
                output_format=image_format,
                input_format="png",
            )
        except Exception as e:
            return _visualization_response(
                f"Error: failed to render mesh preview for job {resolved_job_id}: {e}"
            )
        return _visualization_response(
            (
                f"Successfully generated 'mesh' plot for job {resolved_job_id} "
                f"(NACA{job['naca_code']})."
            ),
            [mesh_bytes],
            mime_type=mime_type,
        )

    try:
        summary, png_bytes = render_visualization(
            resolved_job_id,
            job,
            plot_kind,
            alpha_min=alpha_min,
            alpha_max=alpha_max,
            alpha_points=alpha_points,
        )
    except Exception as e:
        return _visualization_response(
            f"Error: failed to render plot for job {resolved_job_id}: {e}"
        )

    image_bytes_list = [png_bytes]
    mime_type = "image/png"
    if plot_kind == "dashboard":
        try:
            mesh_png_bytes = _mesh_preview_bytes_from_job(job)
            image_bytes_list = [stitch_png_images([png_bytes, mesh_png_bytes])]
        except Exception as e:
            return _visualization_response(
                "Error: failed to render mesh preview for dashboard "
                f"for job {resolved_job_id}: {e}"
            )
    try:
        encoded_images: list[bytes] = []
        for image_bytes in image_bytes_list:
            encoded, mime_type = encode_image_bytes(
                image_bytes,
                output_format=image_format,
                input_format="png",
            )
            encoded_images.append(encoded)
    except Exception as e:
        return _visualization_response(
            f"Error: failed to encode {image_format} output for job {resolved_job_id}: {e}"
        )
    return _visualization_response(summary, encoded_images, mime_type=mime_type)


if __name__ == "__main__":
    import sys

    transport = sys.argv[1] if len(sys.argv) > 1 else "streamable-http"
    mcp.run(transport=transport)
