"""
CFD MCP Server — PoC version

Tools:
  1. generate_airfoil_geometry
  2. generate_2d_mesh         (mocked — NeuralFoil 不需要網格)
  3. run_cfd_solver
  4. check_solver_results
  5. visualize_cfd_results
"""

from __future__ import annotations

import io
import uuid
from pathlib import Path
from typing import Literal

import aerosandbox as asb
import matplotlib

matplotlib.use("Agg")  # headless backend
import matplotlib.pyplot as plt  # noqa: E402

from mcp.server.fastmcp import FastMCP, Image  # noqa: E402

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------
# host="0.0.0.0" 讓 Docker 裡的 OpenWebUI 也能透過 host.docker.internal 連進來
# port=8765 自己挑，避開 8000/8080 之類的常見埠
mcp = FastMCP("cfd-server", host="0.0.0.0", port=8765)

WORKSPACE = Path(__file__).parent / "jobs"
WORKSPACE.mkdir(exist_ok=True)

# In-memory job store. Fine for PoC.
JOBS: dict[str, dict] = {}


def _resolve_in_workspace(path_str: str, suffix: str | None = None) -> Path | None:
    """Best-effort lookup so the LLM doesn't have to thread exact paths.

    1. If `path_str` exists as-is, return it.
    2. Otherwise search WORKSPACE recursively for a basename match.
    3. As last resort, return the most recently modified file with `suffix`.
    """
    p = Path(path_str)
    if p.exists():
        return p
    basename = p.name
    matches = list(WORKSPACE.rglob(basename))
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


# ---------------------------------------------------------------------------
# Tool 1: Geometry
# ---------------------------------------------------------------------------
@mcp.tool()
def generate_airfoil_geometry(
    naca_code: str,
    chord_length: float = 1.0,
) -> dict:
    """Generate NACA 4-digit airfoil 2D coordinates and save to a .dat file.

    Args:
        naca_code: 4-digit NACA code, e.g. "0012", "2412".
        chord_length: Chord length in meters. Default 1.0.

    Returns:
        dict with keys: status, file_path, naca_code, chord_length, n_points
    """
    try:
        af = asb.Airfoil(name=f"naca{naca_code}")
        coords = af.coordinates * chord_length  # scale by chord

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
# Tool 2: Mesh (mocked for PoC — NeuralFoil/XFOIL don't need a mesh)
# ---------------------------------------------------------------------------
@mcp.tool()
def generate_2d_mesh(
    geometry_file: str,
    domain_size: float = 15.0,
    mesh_density: Literal["coarse", "medium", "fine"] = "medium",
) -> dict:
    """Generate a 2D C-mesh around the airfoil. (PoC: returns mock data.)

    Args:
        geometry_file: Path to the .dat file from generate_airfoil_geometry.
        domain_size: Far-field size, multiples of chord length.
        mesh_density: One of "coarse", "medium", "fine".
    """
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

    # Find the .dat file in the same directory.
    dat_files = list(mesh_path.parent.glob("naca*.dat"))
    if not dat_files:
        return {"status": "error", "message": "No NACA .dat found in case dir"}
    naca_code = dat_files[0].stem.replace("naca", "")

    # Reynolds number — assume sea-level air, chord = 1m for now.
    nu = 1.5e-5
    Re = velocity * 1.0 / nu

    af = asb.Airfoil(name=f"naca{naca_code}")
    res = af.get_aero_from_neuralfoil(
        alpha=angle_of_attack, Re=Re, mach=velocity / 343.0
    )

    job_id = uuid.uuid4().hex[:12]
    work_dir = WORKSPACE / f"job_{job_id}"
    work_dir.mkdir()

    JOBS[job_id] = {
        "status": "converged",
        "is_converged": True,
        "cl": float(res["CL"][0]),
        "cd": float(res["CD"][0]),
        "cm": float(res["CM"][0]),
        "naca_code": naca_code,
        "velocity": velocity,
        "aoa": angle_of_attack,
        "reynolds": Re,
        "work_dir": str(work_dir),
    }

    return {
        "status": "running",  # spec says "running" even though we're done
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
        job_id: The exact job_id returned by run_cfd_solver.
                If empty or unknown, falls back to the most recent job.
    """
    if job_id not in JOBS:
        if not JOBS:
            return {"status": "failed", "message": "No jobs have been run yet."}
        # Fallback: use the most recently created job.
        job_id = list(JOBS.keys())[-1]

    j = JOBS[job_id]
    return {
        "status": j["status"],
        "is_converged": j["is_converged"],
        "cl": j["cl"],
        "cd": j["cd"],
        "cm": j["cm"],
    }


# ---------------------------------------------------------------------------
# Tool 5: Visualize
# ---------------------------------------------------------------------------
@mcp.tool()
def visualize_cfd_results(
    job_id: str = "",
    variable: Literal["pressure", "velocity", "mach"] = "pressure",
    plot_type: Literal["contour", "streamline"] = "contour",
) -> Image:
    """Render airfoil + result annotations. (PoC: simplified plot.)

    Args:
        job_id: The exact job_id returned by run_cfd_solver.
                If empty or unknown, falls back to the most recent job.
    """
    if job_id not in JOBS:
        if not JOBS:
            raise ValueError("No jobs have been run yet.")
        job_id = list(JOBS.keys())[-1]

    j = JOBS[job_id]
    af = asb.Airfoil(name=f"naca{j['naca_code']}")
    coords = af.coordinates

    fig, ax = plt.subplots(figsize=(8, 4))
    ax.fill(coords[:, 0], coords[:, 1], color="#444", alpha=0.85)
    ax.plot(coords[:, 0], coords[:, 1], color="black", linewidth=1.2)
    ax.set_aspect("equal")
    ax.set_xlim(-0.2, 1.2)
    ax.set_ylim(-0.4, 0.4)
    ax.grid(True, alpha=0.3)
    ax.set_title(
        f"NACA{j['naca_code']} | α={j['aoa']}° | V={j['velocity']} m/s\n"
        f"CL={j['cl']:.4f}  CD={j['cd']:.4f}  CM={j['cm']:.4f}  "
        f"({variable}/{plot_type})"
    )
    ax.set_xlabel("x/c")
    ax.set_ylabel("y/c")

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    plt.close(fig)

    return Image(data=buf.getvalue(), format="png")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
# 支援兩種啟動方式：
#   uv run python server.py              → streamable-http (給 OpenWebUI 用)
#   uv run python server.py stdio        → stdio (給 MCP Inspector / test_client.py 用)
if __name__ == "__main__":
    import sys

    transport = sys.argv[1] if len(sys.argv) > 1 else "streamable-http"
    mcp.run(transport=transport)
