"""End-to-end test of the CFD MCP server via stdio transport."""

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from starlette.testclient import TestClient


def _extract_json(result) -> dict:
    """Pull the JSON dict out of a tool's structured/text content."""
    if getattr(result, "structuredContent", None):
        return result.structuredContent
    for block in result.content:
        if getattr(block, "type", None) == "text":
            return json.loads(block.text)
    raise RuntimeError(f"No JSON content in result: {result}")


async def main() -> None:
    here = Path(__file__).resolve().parent
    repo_root = here.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    from cfd_server.app.interfaces.mcp.server import mcp

    params = StdioServerParameters(
        command="uv",
        args=["run", "python", "-m", "cfd_server", "stdio"],
        cwd=str(repo_root),
    )

    saved: list[Path] = []
    download_checks: list[dict] = []

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            print("=" * 60)
            print(f"Connected. Found {len(tools.tools)} tools:")
            for t in tools.tools:
                print(f"  - {t.name}")
            print("=" * 60)

            # Step 1: Geometry
            print("\n[1/5] generate_airfoil_geometry(naca_code='0012')")
            r1 = await session.call_tool(
                "generate_airfoil_geometry",
                {
                    "naca_code": "0012",
                    "chord_length": 1.0,
                    "n_points_per_side": 180,
                    "normalize_geometry": True,
                },
            )
            d1 = _extract_json(r1)
            print(json.dumps(d1, indent=2))
            assert d1["status"] == "success", d1

            print("\n[1b/5] generate_airfoil_geometry(naca_code='23012')")
            r1b = await session.call_tool(
                "generate_airfoil_geometry",
                {
                    "naca_code": "23012",
                    "chord_length": 1.0,
                    "n_points_per_side": 80,
                    "normalize_geometry": True,
                },
            )
            d1b = _extract_json(r1b)
            print(json.dumps(d1b, indent=2))
            assert d1b["status"] == "success", d1b
            assert d1b["naca_code"] == "23012", d1b

            print("\n[1c/5] generate_airfoil_geometry(naca_code='63-215') should fail clearly")
            r1c = await session.call_tool(
                "generate_airfoil_geometry",
                {
                    "naca_code": "63-215",
                    "chord_length": 1.0,
                    "n_points_per_side": 80,
                    "normalize_geometry": True,
                },
            )
            d1c = _extract_json(r1c)
            print(json.dumps(d1c, indent=2))
            assert d1c["status"] == "error", d1c
            assert "6-series" in d1c["message"], d1c

            # Step 2: Mesh
            print("\n[2/5] generate_2d_mesh(...)")
            r2 = await session.call_tool(
                "generate_2d_mesh",
                {
                    "geometry_file": d1["file_path"],
                    "mesh_density": "medium",
                    "wake_length": 18.0,
                    "surface_points": 260,
                    "boundary_layer_layers": 35,
                    "growth_rate": 1.18,
                    "target_y_plus": 1.0,
                },
            )
            d2 = _extract_json(r2)
            print(json.dumps(d2, indent=2))
            assert d2["status"] == "success", d2
            assert Path(d2["mesh_image_file"]).is_file(), d2

            print("\n[2b/5] run_cfd_solver(solver_backend='su2') should fail clearly")
            r2b = await session.call_tool(
                "run_cfd_solver",
                {
                    "mesh_file": d2["mesh_file"],
                    "velocity": 30.0,
                    "angle_of_attack": 5.0,
                    "solver_backend": "su2",
                    "max_iterations": 5,
                },
            )
            d2b = _extract_json(r2b)
            print(json.dumps(d2b, indent=2))
            assert d2b["status"] == "error", d2b
            assert d2b["solver_backend"] == "su2", d2b

            print("\n[2c/5] generate_2d_mesh(mesh_format='su2')")
            r2c = await session.call_tool(
                "generate_2d_mesh",
                {
                    "geometry_file": d1["file_path"],
                    "mesh_density": "coarse",
                    "mesh_format": "su2",
                    "domain_size": 8.0,
                    "wake_length": 10.0,
                    "surface_points": 80,
                    "boundary_layer_layers": 0,
                    "gmsh_timeout_seconds": 60,
                },
            )
            d2c = _extract_json(r2c)
            print(json.dumps(d2c, indent=2))
            if d2c["status"] == "success":
                assert d2c["mesh_format"] == "su2", d2c
                assert d2c["solver_effective"], d2c
                assert {"airfoil", "farfield"}.issubset(
                    set(d2c["mesh_stats"]["marker_tags"])
                ), d2c
                assert Path(d2c["mesh_image_file"]).is_file(), d2c
            else:
                assert "gmsh was not found" in d2c["message"], d2c

            # Step 3: Solve
            print("\n[3/5] run_cfd_solver(velocity=30, aoa=5)")
            r3 = await session.call_tool(
                "run_cfd_solver",
                {
                    "mesh_file": d2["mesh_file"],
                    "velocity": 30.0,
                    "angle_of_attack": 5.0,
                    "n_crit": 8.5,
                    "xtr_upper": 0.95,
                    "xtr_lower": 1.0,
                    "model_size": "large",
                    "include_360_deg_effects": True,
                },
            )
            d3 = _extract_json(r3)
            print(json.dumps(d3, indent=2))
            assert "job_id" in d3, d3
            assert d3["status"] == "converged", d3
            assert d3["n_crit"] == 8.5, d3

            # Step 4: Check
            print(f"\n[4/5] check_solver_results(job_id={d3['job_id']})")
            r4 = await session.call_tool(
                "check_solver_results", {"job_id": d3["job_id"]}
            )
            d4 = _extract_json(r4)
            print(json.dumps(d4, indent=2))
            assert d4["is_converged"], d4

            # Step 5: Visualize — try every plot_kind
            for kind in ["summary", "cp", "polar", "drag_polar", "mesh", "dashboard"]:
                print(f"\n[5/5] visualize_cfd_results(plot_kind='{kind}')")
                r5 = await session.call_tool(
                    "visualize_cfd_results",
                    {
                        "job_id": d3["job_id"],
                        "plot_kind": kind,
                        "alpha_min": -8.0,
                        "alpha_max": 18.0,
                        "alpha_points": 27,
                    },
                )
                d5 = _extract_json(r5)
                print(
                    json.dumps(
                        {
                            "status": d5["status"],
                            "summary": d5["summary"],
                            "artifact": d5["artifact"]["filename"] if d5["artifact"] else None,
                        },
                        indent=2,
                    )
                )
                assert d5["status"] == "success", d5
                if not d5["summary"]:
                    raise RuntimeError(f"No summary returned for {kind}: {r5}")
                artifact = d5["artifact"]
                assert artifact is not None, d5
                assert artifact["mimeType"] == "image/jpeg", d5
                artifact_path = Path(artifact["file_path"])
                assert artifact_path.is_file(), d5
                saved.append(artifact_path)
                download_checks.append(artifact)
                print(
                    f"  → artifact: {artifact['filename']} "
                    f"({artifact['size_bytes']} bytes)"
                )

            print("\n[5b/5] visualize_cfd_results(plot_kind='summary', image_format='png')")
            r5b = await session.call_tool(
                "visualize_cfd_results",
                {
                    "job_id": d3["job_id"],
                    "plot_kind": "summary",
                    "image_format": "png",
                },
            )
            d5b = _extract_json(r5b)
            assert d5b["status"] == "success", d5b
            assert d5b["artifact"] is not None, d5b
            assert d5b["artifact"]["mimeType"] == "image/png", d5b
            png_path = Path(d5b["artifact"]["file_path"])
            assert png_path.is_file(), d5b
            saved.append(png_path)
            download_checks.append(d5b["artifact"])
            print(
                f"  → artifact: {d5b['artifact']['filename']} "
                f"({d5b['artifact']['size_bytes']} bytes)"
            )

    print("\n[6/6] artifact download endpoint")
    app = mcp.streamable_http_app()
    with TestClient(app) as client:
        for artifact in download_checks[-2:]:
            response = client.get(artifact["download_url"])
            assert response.status_code == 200, artifact
            assert response.headers["content-type"].startswith(artifact["mimeType"]), artifact
            assert artifact["filename"] in response.headers.get("content-disposition", ""), artifact
            assert response.content == Path(artifact["file_path"]).read_bytes(), artifact
            print(f"  → downloaded: {artifact['filename']} ({len(response.content)} bytes)")

    print("\n" + "=" * 60)
    print("ALL STEPS PASSED")
    print(f"  CL = {d4['cl']:.4f}")
    print(f"  CD = {d4['cd']:.4f}")
    print(f"  CM = {d4['cm']:.4f}")
    print("  Artifacts:")
    for p in saved:
        print(f"    - {p}")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
