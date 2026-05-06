"""
CFD MCP Server — PoC version

Tools:
  1. generate_airfoil_geometry
  2. generate_2d_mesh         (mocked — NeuralFoil 不需要網格)
  3. run_cfd_solver
  4. check_solver_results
  5. visualize_cfd_results    (multiple plot_kind: cp/polar/dashboard/summary)
"""

from __future__ import annotations

import io
import json
import re
import uuid
from pathlib import Path
from typing import Any, Literal

import aerosandbox as asb
import matplotlib
import numpy as np

matplotlib.use("Agg")  # headless backend
import matplotlib.pyplot as plt  # noqa: E402

from mcp.server.fastmcp import FastMCP, Image  # noqa: E402

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------
mcp = FastMCP("cfd-server", host="0.0.0.0", port=8765)

WORKSPACE = (Path(__file__).parent / "jobs").resolve()
WORKSPACE.mkdir(parents=True, exist_ok=True)

JOBS: dict[str, dict[str, Any]] = {}

NACA_4_RE = re.compile(r"^\d{4}$")
MESH_CELL_COUNTS = {"coarse": 8000, "medium": 25000, "fine": 80000}
AIR_KINEMATIC_VISCOSITY = 1.5e-5
SPEED_OF_SOUND = 343.0
MAX_SURROGATE_MACH = 0.8

# NeuralFoil samples 32 chordwise stations on each surface, cosine-clustered
# (denser near LE/TE). We approximate with cell-center cosine spacing.
NF_N = 32
_i = np.arange(NF_N)
NF_X_STATIONS = 0.5 * (1.0 - np.cos(np.pi * (2 * _i + 1) / (2 * NF_N)))


def _error(message: str, **extra: Any) -> dict[str, Any]:
    return {"status": "error", "message": message, **extra}


def _normalize_naca_code(naca_code: str) -> tuple[str | None, str | None]:
    code = str(naca_code).strip().lower()
    if code.startswith("naca"):
        code = code[4:]
    if not NACA_4_RE.fullmatch(code):
        return None, "naca_code must be a NACA 4-digit code, e.g. '0012' or '2412'."
    return code, None


def _finite_float(
    value: float,
    name: str,
    *,
    min_value: float | None = None,
    min_inclusive: bool = True,
) -> tuple[float | None, str | None]:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None, f"{name} must be a number."
    if not np.isfinite(parsed):
        return None, f"{name} must be finite."
    if min_value is not None:
        ok = parsed >= min_value if min_inclusive else parsed > min_value
        if not ok:
            comparator = ">=" if min_inclusive else ">"
            return None, f"{name} must be {comparator} {min_value}."
    return parsed, None


def _positive_float(value: float, name: str) -> tuple[float | None, str | None]:
    return _finite_float(value, name, min_value=0.0, min_inclusive=False)


def _positive_int(value: int, name: str) -> tuple[int | None, str | None]:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None, f"{name} must be an integer."
    if parsed <= 0:
        return None, f"{name} must be > 0."
    return parsed, None


def _is_in_workspace(path: Path) -> bool:
    try:
        path.resolve().relative_to(WORKSPACE)
    except ValueError:
        return False
    return True


def _resolve_in_workspace(path_str: str, suffix: str | None = None) -> Path | None:
    """Best-effort lookup that never accepts files outside WORKSPACE."""
    raw = str(path_str).strip()
    p = Path(raw) if raw else Path()

    candidates: list[Path] = []
    if raw:
        if p.is_absolute():
            candidates.append(p)
        else:
            candidates.append(WORKSPACE / p)
            candidates.append((Path.cwd() / p).resolve())

    for candidate in candidates:
        resolved = candidate.resolve()
        if not _is_in_workspace(resolved):
            continue
        if resolved.is_file() and (suffix is None or resolved.suffix == suffix):
            return resolved

    if raw and p.is_absolute():
        return None

    if raw and p.name:
        matches = sorted(
            (
                f
                for f in WORKSPACE.rglob(p.name)
                if f.is_file() and (suffix is None or f.suffix == suffix)
            ),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        if matches:
            return matches[0].resolve()

    if raw:
        return None

    if suffix:
        candidates = sorted(
            (f for f in WORKSPACE.rglob(f"*{suffix}") if f.is_file()),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            return candidates[0].resolve()
    return None


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def _mesh_metadata_path(mesh_path: Path) -> Path:
    return mesh_path.with_suffix(".json")


def _geometry_metadata(geom_path: Path) -> dict[str, Any]:
    meta_path = geom_path.parent / "geometry.json"
    if meta_path.exists():
        try:
            return _read_json(meta_path)
        except (OSError, json.JSONDecodeError):
            pass

    code, _ = _normalize_naca_code(geom_path.stem)
    return {
        "naca_code": code,
        "chord_length": 1.0,
        "file_path": str(geom_path),
    }


def _mesh_metadata(mesh_path: Path) -> dict[str, Any] | None:
    meta_path = _mesh_metadata_path(mesh_path)
    if meta_path.exists():
        try:
            return _read_json(meta_path)
        except (OSError, json.JSONDecodeError):
            return None

    dat_files = sorted(mesh_path.parent.glob("naca*.dat"))
    if not dat_files:
        return None
    geom_meta = _geometry_metadata(dat_files[0])
    return {
        "mesh_file": str(mesh_path),
        "geometry_file": str(dat_files[0]),
        "naca_code": geom_meta.get("naca_code"),
        "chord_length": geom_meta.get("chord_length", 1.0),
        "mesh_density": "unknown",
    }


def _json_ready_job(job: dict[str, Any]) -> dict[str, Any]:
    serializable = dict(job)
    for key in ("cp_upper", "cp_lower"):
        value = serializable.get(key)
        if isinstance(value, np.ndarray):
            serializable[key] = value.tolist()
    return serializable


def _job_result_path(job_id: str) -> Path:
    return WORKSPACE / f"job_{job_id}" / "result.json"


def _store_job(job_id: str, job: dict[str, Any]) -> None:
    JOBS[job_id] = job
    _write_json(_job_result_path(job_id), _json_ready_job(job))


def _load_job(job_id: str) -> dict[str, Any] | None:
    if job_id in JOBS:
        return JOBS[job_id]

    result_path = _job_result_path(job_id)
    if not result_path.exists():
        return None

    try:
        job = _read_json(result_path)
    except (OSError, json.JSONDecodeError):
        return None

    JOBS[job_id] = job
    return job


def _latest_job_id() -> str | None:
    if JOBS:
        return next(reversed(JOBS))

    result_files = sorted(
        WORKSPACE.glob("job_*/result.json"),
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )
    if not result_files:
        return None
    return result_files[0].parent.name.removeprefix("job_")


def _resolve_job(job_id: str) -> tuple[str | None, dict[str, Any] | None]:
    requested = str(job_id).strip()
    if requested:
        job = _load_job(requested)
        if job is not None:
            return requested, job

    latest_id = _latest_job_id()
    if latest_id is None:
        return None, None
    return latest_id, _load_job(latest_id)


def _extract_cp_distribution(nf_result: dict) -> tuple[np.ndarray, np.ndarray]:
    """From a NeuralFoil result dict, derive (Cp_upper, Cp_lower) at NF_X_STATIONS.

    Uses Bernoulli: Cp = 1 - (ue/vinf)^2 from the bl edge-velocity outputs.
    """
    cp_u = np.array(
        [1.0 - float(nf_result[f"upper_bl_ue/vinf_{i}"][0]) ** 2 for i in range(NF_N)]
    )
    cp_l = np.array(
        [1.0 - float(nf_result[f"lower_bl_ue/vinf_{i}"][0]) ** 2 for i in range(NF_N)]
    )
    return cp_u, cp_l


def _run_neuralfoil(naca_code: str, alpha: float, Re: float, mach: float) -> dict:
    af = asb.Airfoil(name=f"naca{naca_code}")
    return af.get_aero_from_neuralfoil(alpha=alpha, Re=Re, mach=mach)


def _compute_polar(
    naca_code: str,
    Re: float,
    mach: float,
    alpha_min: float = -10.0,
    alpha_max: float = 20.0,
    n_points: int = 31,
) -> dict[str, np.ndarray]:
    """Sweep alpha and collect CL, CD, CM. Uses NeuralFoil's vectorized call."""
    alphas = np.linspace(alpha_min, alpha_max, n_points)
    af = asb.Airfoil(name=f"naca{naca_code}")
    res = af.get_aero_from_neuralfoil(alpha=alphas, Re=Re, mach=mach)
    return {
        "alpha": alphas,
        "CL": np.array(res["CL"]),
        "CD": np.array(res["CD"]),
        "CM": np.array(res["CM"]),
    }


def _lift_to_drag(cl: float, cd: float) -> float:
    return float("inf") if abs(cd) < 1e-12 else cl / cd


# ---------------------------------------------------------------------------
# Tool 1: Geometry
# ---------------------------------------------------------------------------
@mcp.tool()
def generate_airfoil_geometry(naca_code: str, chord_length: float = 1.0) -> dict:
    """Generate NACA 4-digit airfoil 2D coordinates and save to a .dat file.

    Args:
        naca_code: 4-digit NACA code, e.g. "0012", "2412".
        chord_length: Chord length in meters. Default 1.0.

    Returns:
        dict with keys: status, file_path, naca_code, chord_length, n_points
    """
    naca_code, validation_error = _normalize_naca_code(naca_code)
    if validation_error:
        return _error(validation_error)

    chord_length, validation_error = _positive_float(chord_length, "chord_length")
    if validation_error:
        return _error(validation_error)

    try:
        af = asb.Airfoil(name=f"naca{naca_code}")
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
        }
        _write_json(out_dir / "geometry.json", result)
        return result
    except Exception as e:
        return _error(str(e))


# ---------------------------------------------------------------------------
# Tool 2: Mesh (mocked for PoC — NeuralFoil 不需要網格)
# ---------------------------------------------------------------------------
@mcp.tool()
def generate_2d_mesh(
    geometry_file: str,
    domain_size: float = 15.0,
    mesh_density: Literal["coarse", "medium", "fine"] = "medium",
) -> dict:
    """Generate a 2D C-mesh around the airfoil. (PoC: returns mock data.)"""
    geom_path = _resolve_in_workspace(geometry_file, suffix=".dat")
    if geom_path is None:
        return _error(f"Geometry not found in workspace: {geometry_file}")

    domain_size, validation_error = _positive_float(domain_size, "domain_size")
    if validation_error:
        return _error(validation_error)

    if mesh_density not in MESH_CELL_COUNTS:
        allowed = ", ".join(MESH_CELL_COUNTS)
        return _error(f"mesh_density must be one of: {allowed}.")

    geom_meta = _geometry_metadata(geom_path)
    naca_code, validation_error = _normalize_naca_code(geom_meta.get("naca_code", ""))
    if validation_error:
        return _error(f"Could not infer a valid NACA code from {geom_path.name}.")

    chord_length, validation_error = _positive_float(
        geom_meta.get("chord_length", 1.0), "chord_length"
    )
    if validation_error:
        return _error(f"Invalid geometry metadata: {validation_error}")

    cell_count = MESH_CELL_COUNTS[mesh_density]
    mesh_path = geom_path.parent / f"mesh_{mesh_density}.msh"
    mesh_path.write_text(
        "\n".join(
            [
                "# mock mesh generated by mcp-server-for-cfd",
                f"# naca_code={naca_code}",
                f"# chord_length={chord_length}",
                f"# domain_size={domain_size}",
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
        "mesh_density": mesh_density,
        "total_cells": cell_count,
        "quality_report": f"max skewness 0.42 (mock), density={mesh_density}",
    }
    _write_json(_mesh_metadata_path(mesh_path), result)
    return result


# ---------------------------------------------------------------------------
# Tool 3: Solver
# ---------------------------------------------------------------------------
@mcp.tool()
def run_cfd_solver(
    mesh_file: str,
    velocity: float,
    angle_of_attack: float,
    max_iterations: int = 1000,
) -> dict:
    """Run the CFD solver. PoC: synchronous (NeuralFoil is < 1s).

    Args:
        mesh_file: Path to mesh.
        velocity: Free-stream velocity in m/s.
        angle_of_attack: AoA in degrees.
        max_iterations: Ignored in PoC (kept for API compatibility).
    """
    mesh_path = _resolve_in_workspace(mesh_file, suffix=".msh")
    if mesh_path is None:
        return _error(f"Mesh not found in workspace: {mesh_file}")

    velocity, validation_error = _positive_float(velocity, "velocity")
    if validation_error:
        return _error(validation_error)

    angle_of_attack, validation_error = _finite_float(
        angle_of_attack, "angle_of_attack"
    )
    if validation_error:
        return _error(validation_error)

    _, validation_error = _positive_int(max_iterations, "max_iterations")
    if validation_error:
        return _error(validation_error)

    mesh_meta = _mesh_metadata(mesh_path)
    if mesh_meta is None:
        return _error("Mesh metadata not found and no sibling NACA .dat is available.")

    naca_code, validation_error = _normalize_naca_code(mesh_meta.get("naca_code", ""))
    if validation_error:
        return _error("Mesh metadata does not contain a valid NACA code.")

    chord_length, validation_error = _positive_float(
        mesh_meta.get("chord_length", 1.0), "chord_length"
    )
    if validation_error:
        return _error(f"Invalid mesh metadata: {validation_error}")

    reynolds = velocity * chord_length / AIR_KINEMATIC_VISCOSITY
    mach = velocity / SPEED_OF_SOUND
    if mach >= MAX_SURROGATE_MACH:
        return _error(
            "velocity is outside this NeuralFoil PoC's supported range: "
            f"Mach must be < {MAX_SURROGATE_MACH:.1f} (got {mach:.3f})."
        )

    try:
        nf_result = _run_neuralfoil(naca_code, angle_of_attack, reynolds, mach)
    except Exception as e:
        return _error(f"NeuralFoil failed: {e}")

    job_id = uuid.uuid4().hex[:12]
    work_dir = WORKSPACE / f"job_{job_id}"
    work_dir.mkdir()

    # Cache full NF result + derived Cp so visualization is instant.
    cp_u, cp_l = _extract_cp_distribution(nf_result)

    job = {
        "status": "converged",
        "is_converged": True,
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
        "mach": mach,
        "mesh_file": str(mesh_path),
        "cp_upper": cp_u,
        "cp_lower": cp_l,
        "work_dir": str(work_dir),
    }
    _store_job(job_id, job)

    return {
        "status": "converged",
        "job_id": job_id,
        "is_converged": True,
        "working_dir": str(work_dir),
        "cl": job["cl"],
        "cd": job["cd"],
        "cm": job["cm"],
        "reynolds": reynolds,
        "mach": mach,
    }


# ---------------------------------------------------------------------------
# Tool 4: Check results
# ---------------------------------------------------------------------------
@mcp.tool()
def check_solver_results(job_id: str = "") -> dict:
    """Check solver status and retrieve CL/CD.

    Args:
        job_id: Exact job_id from run_cfd_solver. Empty/unknown → most recent.
    """
    resolved_job_id, j = _resolve_job(job_id)
    if resolved_job_id is None or j is None:
        return {"status": "failed", "message": "No jobs have been run yet."}

    return {
        "job_id": resolved_job_id,
        "status": j["status"],
        "is_converged": j["is_converged"],
        "cl": j["cl"],
        "cd": j["cd"],
        "cm": j["cm"],
        "cpmin": j["cpmin"],
        "transition_top_x_over_c": j["top_xtr"],
        "transition_bot_x_over_c": j["bot_xtr"],
    }


# ---------------------------------------------------------------------------
# Plot helpers
# ---------------------------------------------------------------------------
def _plot_airfoil(ax, naca_code: str, aoa_deg: float = 0.0) -> None:
    """Draw the airfoil shape (optionally rotated by aoa for visual cue)."""
    af = asb.Airfoil(name=f"naca{naca_code}")
    coords = af.coordinates.copy()
    if aoa_deg != 0.0:
        a = np.deg2rad(-aoa_deg)
        R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
        coords = coords @ R.T
    ax.fill(coords[:, 0], coords[:, 1], color="#444", alpha=0.85)
    ax.plot(coords[:, 0], coords[:, 1], color="black", linewidth=1.0)
    ax.set_aspect("equal")
    ax.set_xlim(-0.2, 1.2)
    ax.set_ylim(-0.4, 0.4)
    ax.grid(True, alpha=0.3)
    ax.set_xlabel("x/c")
    ax.set_ylabel("y/c")


def _plot_cp(ax, j: dict) -> None:
    """Cp distribution along chord (note inverted y-axis convention)."""
    cp_upper = np.asarray(j["cp_upper"], dtype=float)
    cp_lower = np.asarray(j["cp_lower"], dtype=float)
    ax.plot(NF_X_STATIONS, cp_upper, "-o", ms=3, color="#1f77b4", label="Upper")
    ax.plot(NF_X_STATIONS, cp_lower, "-s", ms=3, color="#d62728", label="Lower")
    ax.axhline(0.0, color="grey", lw=0.5, ls="--")
    ax.invert_yaxis()  # convention: -Cp up
    ax.set_xlabel("x/c")
    ax.set_ylabel("Cp")
    ax.set_title(f"Pressure distribution (α={j['aoa']}°)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best", fontsize=9)


def _plot_polar_cl_cd_alpha(ax, polar: dict, current_aoa: float, current_cl: float) -> None:
    """CL & CD vs alpha on a twin-axis plot."""
    ax2 = ax.twinx()
    ax.plot(polar["alpha"], polar["CL"], "-o", ms=3, color="#1f77b4", label="CL")
    ax2.plot(polar["alpha"], polar["CD"], "-s", ms=3, color="#d62728", label="CD")
    ax.axvline(current_aoa, color="black", lw=0.5, ls=":", alpha=0.6)
    ax.scatter([current_aoa], [current_cl], color="#1f77b4", s=60, zorder=5,
               edgecolor="black", linewidth=1.0)
    ax.set_xlabel("α (deg)")
    ax.set_ylabel("CL", color="#1f77b4")
    ax2.set_ylabel("CD", color="#d62728")
    ax.tick_params(axis="y", labelcolor="#1f77b4")
    ax2.tick_params(axis="y", labelcolor="#d62728")
    ax.grid(True, alpha=0.3)
    ax.set_title("Lift & Drag polar")


def _plot_drag_polar(ax, polar: dict, current_cd: float, current_cl: float) -> None:
    """CL vs CD (drag polar)."""
    ax.plot(polar["CD"], polar["CL"], "-o", ms=3, color="#2ca02c")
    ax.scatter([current_cd], [current_cl], color="black", s=60, zorder=5,
               edgecolor="white", linewidth=1.5, label="current α")
    ax.set_xlabel("CD")
    ax.set_ylabel("CL")
    ax.set_title("Drag polar (CL vs CD)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best", fontsize=9)


# ---------------------------------------------------------------------------
# Tool 5: Visualize
# ---------------------------------------------------------------------------
@mcp.tool()
def visualize_cfd_results(
    job_id: str = "",
    plot_kind: Literal["dashboard", "cp", "polar", "drag_polar", "summary"] = "dashboard",
) -> list:
    """Render visualization for a CFD job.

    Args:
        job_id: Exact job_id from run_cfd_solver. Empty/unknown → most recent.
        plot_kind: Which plot to produce.
            - "dashboard" (default): 2x2 panel — airfoil + Cp + polar + drag polar.
            - "cp": Pressure-coefficient distribution along chord.
            - "polar": CL & CD vs angle of attack (sweep).
            - "drag_polar": CL vs CD curve.
            - "summary": Airfoil shape with CL/CD numbers in title (legacy).
    """
    valid_plot_kinds = {"dashboard", "cp", "polar", "drag_polar", "summary"}
    if plot_kind not in valid_plot_kinds:
        allowed = ", ".join(sorted(valid_plot_kinds))
        return [f"Error: plot_kind must be one of: {allowed}."]

    resolved_job_id, j = _resolve_job(job_id)
    if resolved_job_id is None or j is None:
        return ["Error: No jobs have been run yet."]

    title_main = (
        f"NACA{j['naca_code']} | α={j['aoa']}° | V={j['velocity']} m/s | "
        f"Re={j['reynolds']:.2e} | M={j['mach']:.3f}"
    )
    ld = _lift_to_drag(float(j["cl"]), float(j["cd"]))
    title_results = (
        f"CL={j['cl']:.4f}  CD={j['cd']:.4f}  CM={j['cm']:.4f}  "
        f"L/D={ld:.1f}"
    )

    polar = None  # only computed when needed

    try:
        if plot_kind == "summary":
            fig, ax = plt.subplots(figsize=(8, 4))
            _plot_airfoil(ax, j["naca_code"], aoa_deg=j["aoa"])
            ax.set_title(f"{title_main}\n{title_results}")

        elif plot_kind == "cp":
            fig, ax = plt.subplots(figsize=(8, 5))
            _plot_cp(ax, j)
            fig.suptitle(f"{title_main}\n{title_results}", fontsize=10)

        elif plot_kind == "polar":
            polar = _compute_polar(j["naca_code"], j["reynolds"], j["mach"])
            fig, ax = plt.subplots(figsize=(8, 5))
            _plot_polar_cl_cd_alpha(ax, polar, j["aoa"], j["cl"])
            fig.suptitle(f"{title_main}\n{title_results}", fontsize=10)

        elif plot_kind == "drag_polar":
            polar = _compute_polar(j["naca_code"], j["reynolds"], j["mach"])
            fig, ax = plt.subplots(figsize=(7, 6))
            _plot_drag_polar(ax, polar, j["cd"], j["cl"])
            fig.suptitle(f"{title_main}\n{title_results}", fontsize=10)

        else:  # dashboard
            polar = _compute_polar(j["naca_code"], j["reynolds"], j["mach"])
            fig, axes = plt.subplots(2, 2, figsize=(13, 9))
            _plot_airfoil(axes[0, 0], j["naca_code"], aoa_deg=j["aoa"])
            axes[0, 0].set_title(f"NACA{j['naca_code']} @ α={j['aoa']}°")
            _plot_cp(axes[0, 1], j)
            _plot_polar_cl_cd_alpha(axes[1, 0], polar, j["aoa"], j["cl"])
            _plot_drag_polar(axes[1, 1], polar, j["cd"], j["cl"])
            fig.suptitle(f"{title_main}\n{title_results}", fontsize=11, y=1.00)
            fig.tight_layout()
    except Exception as e:
        return [f"Error: failed to render plot for job {resolved_job_id}: {e}"]

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    plt.close(fig)

    # Build a text summary so the LLM (which can't see images) understands the
    # result and can answer the user. This is critical for non-vision models.
    summary_lines = [
        f"Successfully generated '{plot_kind}' plot for job {resolved_job_id} (NACA{j['naca_code']}).",
        f"Conditions: α={j['aoa']}°, V={j['velocity']} m/s, Re={j['reynolds']:.2e}, M={j['mach']:.3f}",
        f"Results at this α: CL={j['cl']:.4f}, CD={j['cd']:.4f}, CM={j['cm']:.4f}, L/D={ld:.1f}",
    ]
    if plot_kind == "cp":
        cp_upper = np.asarray(j["cp_upper"], dtype=float)
        cp_lower = np.asarray(j["cp_lower"], dtype=float)
        summary_lines.append(
            f"Cp distribution: upper-surface peak suction Cp_min≈{float(np.min(cp_upper)):.3f} "
            f"near x/c={float(NF_X_STATIONS[int(np.argmin(cp_upper))]):.3f}; "
            f"lower-surface stagnation peak Cp_max≈{float(np.max(cp_lower)):.3f}."
        )
    if polar is not None:
        i_clmax = int(np.argmax(polar["CL"]))
        polar_ld = np.divide(
            polar["CL"],
            polar["CD"],
            out=np.full_like(polar["CL"], np.inf, dtype=float),
            where=np.abs(polar["CD"]) >= 1e-12,
        )
        i_ldmax = int(np.argmax(polar_ld))
        summary_lines.append(
            f"Polar sweep α∈[{polar['alpha'][0]:.1f}°, {polar['alpha'][-1]:.1f}°]: "
            f"CL_max={polar['CL'][i_clmax]:.3f} at α={polar['alpha'][i_clmax]:.1f}° (likely stall onset); "
            f"max L/D={polar_ld[i_ldmax]:.1f} at α={polar['alpha'][i_ldmax]:.1f}°."
        )
        if polar["alpha"][i_clmax] >= polar["alpha"][-1] - 1e-6:
            summary_lines.append(
                "Note: CL_max is at the upper edge of the sweep — true stall may "
                "be beyond this α range."
            )
        else:
            summary_lines.append(
                "Note: NeuralFoil accuracy degrades past α≈15°; stall point is "
                "approximate (typical error ±2° / 5–15% in CL_max)."
            )
    summary = "\n".join(summary_lines)

    return [summary, Image(data=buf.getvalue(), format="png")]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
#   uv run python server.py              → streamable-http (給 OpenWebUI)
#   uv run python server.py stdio        → stdio (給 Inspector / test_client)
if __name__ == "__main__":
    import sys
    transport = sys.argv[1] if len(sys.argv) > 1 else "streamable-http"
    mcp.run(transport=transport)
