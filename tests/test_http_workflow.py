from __future__ import annotations

from cfd_server.core.storage import resolve_geometry_path, resolve_mesh_path


INTERNAL_PATH_KEYS = {
    "config_file",
    "file_path",
    "geo_file",
    "geometry_file",
    "gmsh_command",
    "gmsh_stderr_log",
    "gmsh_stdout_log",
    "mesh_file",
    "mesh_image_file",
    "stderr_log",
    "stdout_log",
    "su2_config_file",
    "su2_stderr_log",
    "su2_stdout_log",
    "su2_surface_file",
    "su2_volume_file",
    "surface_file",
    "volume_file",
    "work_dir",
    "working_dir",
}


def assert_no_internal_path_keys(payload: object) -> None:
    if isinstance(payload, dict):
        leaked = INTERNAL_PATH_KEYS.intersection(payload)
        assert not leaked, leaked
        for value in payload.values():
            assert_no_internal_path_keys(value)
    elif isinstance(payload, list):
        for item in payload:
            assert_no_internal_path_keys(item)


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
    assert_no_internal_path_keys(geometry)
    geometry_path = resolve_geometry_path(geometry["geometry_id"])
    assert geometry_path is not None
    assert geometry_path.is_file()

    geometry_23012 = workflow_results["geometry_23012"]
    assert geometry_23012["status"] == "success"
    assert geometry_23012["naca_code"] == "23012"

    invalid = workflow_results["geometry_invalid"]
    assert invalid["status"] == "error"
    assert "6-series" in invalid["message"]


def test_mesh_generation(workflow_results: dict) -> None:
    mesh = workflow_results["mesh"]
    assert mesh["status"] == "success"
    assert_no_internal_path_keys(mesh)
    mesh_path = resolve_mesh_path(mesh["mesh_id"])
    assert mesh_path is not None
    assert mesh_path.is_file()
    assert mesh["has_mesh_preview"] is True

    su2_mesh = workflow_results["mesh_su2"]
    if su2_mesh["status"] == "success":
        assert su2_mesh["mesh_format"] == "su2"
        assert su2_mesh["solver_effective"] is True
        assert {"airfoil", "farfield"}.issubset(set(su2_mesh["mesh_stats"]["marker_tags"]))
        assert_no_internal_path_keys(su2_mesh)
        su2_mesh_path = resolve_mesh_path(su2_mesh["mesh_id"], suffix=".su2")
        assert su2_mesh_path is not None
        assert su2_mesh_path.is_file()
        assert su2_mesh["has_mesh_preview"] is True
    else:
        assert "gmsh was not found" in su2_mesh["message"]


def test_solver_and_result_lookup(workflow_results: dict) -> None:
    solver_su2_error = workflow_results["solver_su2_error"]
    assert solver_su2_error["status"] == "error"
    assert solver_su2_error["solver_backend"] == "su2"
    assert_no_internal_path_keys(solver_su2_error)

    solver = workflow_results["solver"]
    assert solver["status"] == "converged"
    assert solver["job_id"]
    assert solver["n_crit"] == 8.5
    assert_no_internal_path_keys(solver)

    workflow = workflow_results["workflow"]
    assert workflow["status"] == "converged"
    assert workflow["geometry_id"]
    assert workflow["mesh_id"]
    assert workflow["job_id"]
    assert_no_internal_path_keys(workflow)

    solver_check = workflow_results["solver_check"]
    assert solver_check["is_converged"] is True
    assert solver_check["cl"] == solver["cl"]
    assert solver_check["cd"] == solver["cd"]
    assert solver_check["cm"] == solver["cm"]
