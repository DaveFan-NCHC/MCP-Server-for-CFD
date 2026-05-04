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
import uuid
from pathlib import Path
from typing import Literal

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

WORKSPACE = Path(__file__).parent / "jobs"
WORKSPACE.mkdir(exist_ok=True)

JOBS: dict[str, dict] = {}

# NeuralFoil samples 32 chordwise stations on each surface, cosine-clustered
# (denser near LE/TE). We approximate with cell-center cosine spacing.
NF_N = 32
_i = np.arange(NF_N)
NF_X_STATIONS = 0.5 * (1.0 - np.cos(np.pi * (2 * _i + 1) / (2 * NF_N)))


def _resolve_in_workspace(path_str: str, suffix: str | None = None) -> Path | None:
    """Best-effort lookup so the LLM doesn't have to thread exact paths."""
    p = Path(path_str)
    if p.exists():
        return p
    matches = list(WORKSPACE.rglob(p.name))
    if matches:
        return matches[0]
    if suffix:
        candidates = sorted(
            WORKSPACE.rglob(f"*{suffix}"),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            return candidates[0]
    return None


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
    try:
        af = asb.Airfoil(name=f"naca{naca_code}")
        coords = af.coordinates * chord_length

        out_dir = WORKSPACE / f"geom_{naca_code}_{uuid.uuid4().hex[:6]}"
        out_dir.mkdir()
        dat_path = out_dir / f"naca{naca_code}.dat"
        with open(dat_path, "w") as f:
            f.write(f"NACA {naca_code} chord={chord_length}\n")
            for x, y in coords:
                f.write(f"{x:.6f} {y:.6f}\n")

        return {
            "status": "success",
            "file_path": str(dat_path),
            "naca_code": naca_code,
            "chord_length": chord_length,
            "n_points": len(coords),
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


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
        return {"status": "error", "message": f"Geometry not found: {geometry_file}"}

    cell_count = {"coarse": 8000, "medium": 25000, "fine": 80000}[mesh_density]
    mesh_path = geom_path.parent / f"mesh_{mesh_density}.msh"
    mesh_path.write_text(f"# mock mesh, density={mesh_density}\n")

    return {
        "status": "success",
        "mesh_file": str(mesh_path),
        "total_cells": cell_count,
        "quality_report": f"max skewness 0.42 (mock), density={mesh_density}",
    }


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
        mesh_file: Path to mesh (we read NACA code from sibling .dat).
        velocity: Free-stream velocity in m/s.
        angle_of_attack: AoA in degrees.
        max_iterations: Ignored in PoC (kept for API compatibility).
    """
    mesh_path = _resolve_in_workspace(mesh_file, suffix=".msh")
    if mesh_path is None:
        return {"status": "error", "message": f"Mesh not found: {mesh_file}"}

    dat_files = list(mesh_path.parent.glob("naca*.dat"))
    if not dat_files:
        return {"status": "error", "message": "No NACA .dat found in case dir"}
    naca_code = dat_files[0].stem.replace("naca", "")

    nu = 1.5e-5
    Re = velocity * 1.0 / nu
    mach = velocity / 343.0

    nf_result = _run_neuralfoil(naca_code, angle_of_attack, Re, mach)

    job_id = uuid.uuid4().hex[:12]
    work_dir = WORKSPACE / f"job_{job_id}"
    work_dir.mkdir()

    # Cache full NF result + derived Cp so visualization is instant.
    cp_u, cp_l = _extract_cp_distribution(nf_result)

    JOBS[job_id] = {
        "status": "converged",
        "is_converged": True,
        "cl": float(nf_result["CL"][0]),
        "cd": float(nf_result["CD"][0]),
        "cm": float(nf_result["CM"][0]),
        "cpmin": float(nf_result["Cpmin"][0]),
        "top_xtr": float(nf_result["Top_Xtr"][0]),
        "bot_xtr": float(nf_result["Bot_Xtr"][0]),
        "naca_code": naca_code,
        "velocity": velocity,
        "aoa": angle_of_attack,
        "reynolds": Re,
        "mach": mach,
        "cp_upper": cp_u,
        "cp_lower": cp_l,
        "work_dir": str(work_dir),
    }

    return {
        "status": "running",
        "job_id": job_id,
        "working_dir": str(work_dir),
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
    if job_id not in JOBS:
        if not JOBS:
            return {"status": "failed", "message": "No jobs have been run yet."}
        job_id = list(JOBS.keys())[-1]

    j = JOBS[job_id]
    return {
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
    ax.plot(NF_X_STATIONS, j["cp_upper"], "-o", ms=3, color="#1f77b4", label="Upper")
    ax.plot(NF_X_STATIONS, j["cp_lower"], "-s", ms=3, color="#d62728", label="Lower")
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
    variable: Literal["pressure", "velocity", "mach"] = "pressure",
    plot_type: Literal["contour", "streamline"] = "contour",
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
        variable: Legacy parameter, kept for API compatibility (unused).
        plot_type: Legacy parameter, kept for API compatibility (unused).
    """
    if job_id not in JOBS:
        if not JOBS:
            raise ValueError("No jobs have been run yet.")
        job_id = list(JOBS.keys())[-1]
    j = JOBS[job_id]

    title_main = (
        f"NACA{j['naca_code']} | α={j['aoa']}° | V={j['velocity']} m/s | "
        f"Re={j['reynolds']:.2e} | M={j['mach']:.3f}"
    )
    title_results = (
        f"CL={j['cl']:.4f}  CD={j['cd']:.4f}  CM={j['cm']:.4f}  "
        f"L/D={j['cl']/j['cd']:.1f}"
    )

    polar = None  # only computed when needed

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

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    plt.close(fig)

    # Build a text summary so the LLM (which can't see images) understands the
    # result and can answer the user. This is critical for non-vision models.
    summary_lines = [
        f"Successfully generated '{plot_kind}' plot for NACA{j['naca_code']}.",
        f"Conditions: α={j['aoa']}°, V={j['velocity']} m/s, Re={j['reynolds']:.2e}, M={j['mach']:.3f}",
        f"Results at this α: CL={j['cl']:.4f}, CD={j['cd']:.4f}, CM={j['cm']:.4f}, L/D={j['cl']/j['cd']:.1f}",
    ]
    if plot_kind == "cp":
        summary_lines.append(
            f"Cp distribution: upper-surface peak suction Cp_min≈{float(np.min(j['cp_upper'])):.3f} "
            f"near x/c={float(NF_X_STATIONS[int(np.argmin(j['cp_upper']))]):.3f}; "
            f"lower-surface stagnation peak Cp_max≈{float(np.max(j['cp_lower'])):.3f}."
        )
    if polar is not None:
        i_clmax = int(np.argmax(polar["CL"]))
        i_ldmax = int(np.argmax(polar["CL"] / polar["CD"]))
        summary_lines.append(
            f"Polar sweep α∈[{polar['alpha'][0]:.1f}°, {polar['alpha'][-1]:.1f}°]: "
            f"CL_max={polar['CL'][i_clmax]:.3f} at α={polar['alpha'][i_clmax]:.1f}° (likely stall onset); "
            f"max L/D={polar['CL'][i_ldmax]/polar['CD'][i_ldmax]:.1f} at α={polar['alpha'][i_ldmax]:.1f}°."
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
