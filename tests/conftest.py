from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cfd_server.app.interfaces.http.server import app


def _post_json(client: TestClient, path: str, payload: dict) -> dict:
    response = client.post(path, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture(scope="session")
def api_client():
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="session")
def workflow_results(api_client: TestClient) -> dict:
    results: dict = {"visualizations": {}, "artifacts": []}

    results["geometry"] = _post_json(
        api_client,
        "/api/geometry/airfoil",
        {
            "naca_code": "0012",
            "chord_length": 1.0,
            "n_points_per_side": 180,
            "normalize_geometry": True,
        },
    )
    results["geometry_23012"] = _post_json(
        api_client,
        "/api/geometry/airfoil",
        {
            "naca_code": "23012",
            "chord_length": 1.0,
            "n_points_per_side": 80,
            "normalize_geometry": True,
        },
    )
    results["geometry_invalid"] = _post_json(
        api_client,
        "/api/geometry/airfoil",
        {
            "naca_code": "63-215",
            "chord_length": 1.0,
            "n_points_per_side": 80,
            "normalize_geometry": True,
        },
    )

    results["mesh"] = _post_json(
        api_client,
        "/api/meshes/2d",
        {
            "geometry_id": results["geometry"]["geometry_id"],
            "mesh_density": "medium",
            "wake_length": 18.0,
            "surface_points": 260,
            "boundary_layer_layers": 35,
            "growth_rate": 1.18,
            "target_y_plus": 1.0,
        },
    )
    results["solver_su2_error"] = _post_json(
        api_client,
        "/api/solver/run",
        {
            "mesh_id": results["mesh"]["mesh_id"],
            "velocity": 30.0,
            "angle_of_attack": 5.0,
            "solver_backend": "su2",
            "max_iterations": 5,
        },
    )
    results["mesh_su2"] = _post_json(
        api_client,
        "/api/meshes/2d",
        {
            "geometry_id": results["geometry"]["geometry_id"],
            "mesh_density": "coarse",
            "mesh_format": "su2",
            "domain_size": 8.0,
            "wake_length": 10.0,
            "surface_points": 80,
            "boundary_layer_layers": 0,
            "gmsh_timeout_seconds": 60,
        },
    )

    results["solver"] = _post_json(
        api_client,
        "/api/solver/run",
        {
            "mesh_id": results["mesh"]["mesh_id"],
            "velocity": 30.0,
            "angle_of_attack": 5.0,
            "n_crit": 8.5,
            "xtr_upper": 0.95,
            "xtr_lower": 1.0,
            "model_size": "large",
            "include_360_deg_effects": True,
        },
    )
    results["workflow"] = _post_json(
        api_client,
        "/api/workflow/airfoil",
        {
            "naca_code": "0012",
            "velocity": 30.0,
            "angle_of_attack": 5.0,
            "solver_backend": "neuralfoil",
        },
    )
    solver_check_response = api_client.get(
        f"/api/solver/results/{results['solver']['job_id']}"
    )
    assert solver_check_response.status_code == 200, solver_check_response.text
    results["solver_check"] = solver_check_response.json()

    for plot_kind in ["summary", "cp", "polar", "drag_polar", "mesh", "dashboard"]:
        visualization = _post_json(
            api_client,
            "/api/visualizations",
            {
                "job_id": results["solver"]["job_id"],
                "plot_kind": plot_kind,
                "alpha_min": -8.0,
                "alpha_max": 18.0,
                "alpha_points": 27,
            },
        )
        results["visualizations"][plot_kind] = visualization
        if visualization.get("artifact"):
            results["artifacts"].append(visualization["artifact"])

    results["visualization_png"] = _post_json(
        api_client,
        "/api/visualizations",
        {
            "job_id": results["solver"]["job_id"],
            "plot_kind": "summary",
            "image_format": "png",
        },
    )
    if results["visualization_png"].get("artifact"):
        results["artifacts"].append(results["visualization_png"]["artifact"])

    return results


@pytest.fixture(scope="session")
def artifact_client(api_client: TestClient):
    return api_client
