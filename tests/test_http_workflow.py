from __future__ import annotations

from pathlib import Path


def test_api_routes_are_registered(api_client) -> None:
    response = api_client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]

    assert {
        "/",
        "/healthz",
        "/api/geometry/airfoil",
        "/api/meshes/2d",
        "/api/solver/run",
        "/api/solver/results/{job_id}",
        "/api/workflow/airfoil",
        "/api/visualizations",
        "/artifacts/{artifact_id}",
        "/artifacts/{artifact_id}/download",
    }.issubset(paths)


def test_api_routes_have_response_descriptions(api_client) -> None:
    response = api_client.get("/openapi.json")
    assert response.status_code == 200

    for path, operations in response.json()["paths"].items():
        for method, operation in operations.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue

            success_response = operation["responses"].get("200")
            assert success_response is not None, (method, path)
            assert success_response["description"] != "Successful Response", (
                method,
                path,
            )


def test_geometry_generation_and_validation(workflow_results: dict) -> None:
    geometry = workflow_results["geometry"]
    assert geometry["status"] == "success"
    assert Path(geometry["file_path"]).is_file()

    geometry_23012 = workflow_results["geometry_23012"]
    assert geometry_23012["status"] == "success"
    assert geometry_23012["naca_code"] == "23012"

    invalid = workflow_results["geometry_invalid"]
    assert invalid["status"] == "error"
    assert "6-series" in invalid["message"]


def test_mesh_generation(workflow_results: dict) -> None:
    mesh = workflow_results["mesh"]
    assert mesh["status"] == "success"
    assert Path(mesh["mesh_file"]).is_file()
    assert Path(mesh["mesh_image_file"]).is_file()

    su2_mesh = workflow_results["mesh_su2"]
    if su2_mesh["status"] == "success":
        assert su2_mesh["mesh_format"] == "su2"
        assert su2_mesh["solver_effective"] is True
        assert {"airfoil", "farfield"}.issubset(set(su2_mesh["mesh_stats"]["marker_tags"]))
        assert Path(su2_mesh["mesh_image_file"]).is_file()
    else:
        assert "gmsh was not found" in su2_mesh["message"]


def test_solver_and_result_lookup(workflow_results: dict) -> None:
    solver_su2_error = workflow_results["solver_su2_error"]
    assert solver_su2_error["status"] == "error"
    assert solver_su2_error["solver_backend"] == "su2"

    solver = workflow_results["solver"]
    assert solver["status"] == "converged"
    assert solver["job_id"]
    assert solver["n_crit"] == 8.5

    solver_check = workflow_results["solver_check"]
    assert solver_check["is_converged"] is True
    assert solver_check["cl"] == solver["cl"]
    assert solver_check["cd"] == solver["cd"]
    assert solver_check["cm"] == solver["cm"]
