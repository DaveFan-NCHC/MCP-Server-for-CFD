from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from starlette.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cfd_server.app.interfaces.mcp.server import mcp


def extract_json(result) -> dict:
    if getattr(result, "structuredContent", None):
        return result.structuredContent
    for block in result.content:
        if getattr(block, "type", None) == "text":
            return json.loads(block.text)
    raise RuntimeError(f"No JSON content in result: {result}")


async def _collect_workflow_results() -> dict:
    params = StdioServerParameters(
        command="uv",
        args=["run", "python", "-m", "cfd_server", "stdio"],
        cwd=str(REPO_ROOT),
    )

    results: dict = {"visualizations": {}, "artifacts": []}
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            results["tool_names"] = [tool.name for tool in tools.tools]

            results["geometry"] = extract_json(
                await session.call_tool(
                    "generate_airfoil_geometry",
                    {
                        "naca_code": "0012",
                        "chord_length": 1.0,
                        "n_points_per_side": 180,
                        "normalize_geometry": True,
                    },
                )
            )
            results["geometry_23012"] = extract_json(
                await session.call_tool(
                    "generate_airfoil_geometry",
                    {
                        "naca_code": "23012",
                        "chord_length": 1.0,
                        "n_points_per_side": 80,
                        "normalize_geometry": True,
                    },
                )
            )
            results["geometry_invalid"] = extract_json(
                await session.call_tool(
                    "generate_airfoil_geometry",
                    {
                        "naca_code": "63-215",
                        "chord_length": 1.0,
                        "n_points_per_side": 80,
                        "normalize_geometry": True,
                    },
                )
            )

            results["mesh"] = extract_json(
                await session.call_tool(
                    "generate_2d_mesh",
                    {
                        "geometry_file": results["geometry"]["file_path"],
                        "mesh_density": "medium",
                        "wake_length": 18.0,
                        "surface_points": 260,
                        "boundary_layer_layers": 35,
                        "growth_rate": 1.18,
                        "target_y_plus": 1.0,
                    },
                )
            )
            results["solver_su2_error"] = extract_json(
                await session.call_tool(
                    "run_cfd_solver",
                    {
                        "mesh_file": results["mesh"]["mesh_file"],
                        "velocity": 30.0,
                        "angle_of_attack": 5.0,
                        "solver_backend": "su2",
                        "max_iterations": 5,
                    },
                )
            )
            results["mesh_su2"] = extract_json(
                await session.call_tool(
                    "generate_2d_mesh",
                    {
                        "geometry_file": results["geometry"]["file_path"],
                        "mesh_density": "coarse",
                        "mesh_format": "su2",
                        "domain_size": 8.0,
                        "wake_length": 10.0,
                        "surface_points": 80,
                        "boundary_layer_layers": 0,
                        "gmsh_timeout_seconds": 60,
                    },
                )
            )

            results["solver"] = extract_json(
                await session.call_tool(
                    "run_cfd_solver",
                    {
                        "mesh_file": results["mesh"]["mesh_file"],
                        "velocity": 30.0,
                        "angle_of_attack": 5.0,
                        "n_crit": 8.5,
                        "xtr_upper": 0.95,
                        "xtr_lower": 1.0,
                        "model_size": "large",
                        "include_360_deg_effects": True,
                    },
                )
            )
            results["solver_check"] = extract_json(
                await session.call_tool(
                    "check_solver_results",
                    {"job_id": results["solver"]["job_id"]},
                )
            )

            for plot_kind in ["summary", "cp", "polar", "drag_polar", "mesh", "dashboard"]:
                visualization = extract_json(
                    await session.call_tool(
                        "visualize_cfd_results",
                        {
                            "job_id": results["solver"]["job_id"],
                            "plot_kind": plot_kind,
                            "alpha_min": -8.0,
                            "alpha_max": 18.0,
                            "alpha_points": 27,
                        },
                    )
                )
                results["visualizations"][plot_kind] = visualization
                if visualization.get("artifact"):
                    results["artifacts"].append(visualization["artifact"])

            results["visualization_png"] = extract_json(
                await session.call_tool(
                    "visualize_cfd_results",
                    {
                        "job_id": results["solver"]["job_id"],
                        "plot_kind": "summary",
                        "image_format": "png",
                    },
                )
            )
            if results["visualization_png"].get("artifact"):
                results["artifacts"].append(results["visualization_png"]["artifact"])

    return results


@pytest.fixture(scope="session")
def workflow_results() -> dict:
    return asyncio.run(_collect_workflow_results())


@pytest.fixture(scope="session")
def artifact_client():
    app = mcp.streamable_http_app()
    with TestClient(app) as client:
        yield client
