from __future__ import annotations

from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP, Image
from pydantic import BaseModel, Field

from cfd_server.app.services.visualization_service import visualize_cfd_results
from cfd_server.app.services.workflow_service import (
    check_solver_results,
    generate_2d_mesh,
    generate_airfoil_geometry,
    run_airfoil_workflow,
    run_cfd_solver,
)
from cfd_server.app.validators.visualization import (
    validate_visualize_cfd_results_inputs,
)
from cfd_server.app.validators.workflow import (
    validate_check_solver_results_inputs,
    validate_generate_2d_mesh_inputs,
    validate_generate_airfoil_geometry_inputs,
    validate_run_airfoil_workflow_inputs,
    validate_run_cfd_solver_inputs,
)
from cfd_server.core.artifacts import load_artifact_record
from cfd_server.core.storage import resolve_job
from cfd_server.models.visualization import VisualizeCfdResultsPayload
from cfd_server.models.workflow import (
    AirfoilGeometryPayload,
    AirfoilWorkflowPayload,
    CheckSolverResultsPayload,
    MeshGenerationPayload,
    SolverRunPayload,
)


def _model_dump(payload: Any) -> dict[str, Any]:
    return payload.model_dump(mode="json", exclude_none=True)


def _artifact_links(artifact_id: str) -> dict[str, str]:
    return {
        "artifact_preview_path": f"/artifacts/{artifact_id}",
        "artifact_download_path": f"/artifacts/{artifact_id}/download",
    }


def _arg(model: type[BaseModel], field_name: str) -> Any:
    model_field = model.model_fields[field_name]
    return Annotated[
        model_field.annotation or Any,
        Field(description=model_field.description),
    ]


def create_mcp_server() -> FastMCP:
    mcp = FastMCP(
        name="CFD Server",
        instructions=(
            "CFD tools for 2D airfoil analysis. Use "
            "generate_airfoil_geometry -> generate_2d_mesh -> run_cfd_solver for the "
            "manual flow, or call run_airfoil_workflow for the one-shot flow. When the "
            "solver backend is su2, poll check_solver_results until the job converges or "
            "fails before asking for visualization."
        ),
        stateless_http=True,
        json_response=True,
        streamable_http_path="/",
    )

    @mcp.tool(name="generate_airfoil_geometry")
    def generate_airfoil_geometry_tool(
        naca_code: _arg(AirfoilGeometryPayload, "naca_code"),
        chord_length: _arg(AirfoilGeometryPayload, "chord_length") = 1.0,
        n_points_per_side: _arg(AirfoilGeometryPayload, "n_points_per_side") = 200,
        normalize_geometry: _arg(AirfoilGeometryPayload, "normalize_geometry") = True,
    ) -> dict[str, Any]:
        """Generate a NACA 4/5-digit airfoil geometry and return a reusable geometry_id."""
        params, error_response = validate_generate_airfoil_geometry_inputs(
            {
                "naca_code": naca_code,
                "chord_length": chord_length,
                "n_points_per_side": n_points_per_side,
                "normalize_geometry": normalize_geometry,
            }
        )
        if error_response:
            return error_response
        return _model_dump(generate_airfoil_geometry(params))

    @mcp.tool(name="generate_2d_mesh")
    def generate_2d_mesh_tool(
        geometry_id: _arg(MeshGenerationPayload, "geometry_id"),
        domain_size: _arg(MeshGenerationPayload, "domain_size") = 15.0,
        mesh_density: _arg(MeshGenerationPayload, "mesh_density") = "medium",
        mesh_format: _arg(MeshGenerationPayload, "mesh_format") = "placeholder",
        wake_length: _arg(MeshGenerationPayload, "wake_length") = 20.0,
        surface_points: _arg(MeshGenerationPayload, "surface_points") = 240,
        boundary_layer_layers: _arg(MeshGenerationPayload, "boundary_layer_layers") = 30,
        first_cell_height: _arg(MeshGenerationPayload, "first_cell_height") = None,
        growth_rate: _arg(MeshGenerationPayload, "growth_rate") = 1.2,
        target_y_plus: _arg(MeshGenerationPayload, "target_y_plus") = None,
        reference_reynolds_number: _arg(MeshGenerationPayload, "reference_reynolds_number") = None,
        gmsh_timeout_seconds: _arg(MeshGenerationPayload, "gmsh_timeout_seconds") = 120,
    ) -> dict[str, Any]:
        """Generate a 2D mesh from a geometry_id for NeuralFoil or SU2 workflows."""
        params, error_response = validate_generate_2d_mesh_inputs(
            {
                "geometry_id": geometry_id,
                "domain_size": domain_size,
                "mesh_density": mesh_density,
                "mesh_format": mesh_format,
                "wake_length": wake_length,
                "surface_points": surface_points,
                "boundary_layer_layers": boundary_layer_layers,
                "first_cell_height": first_cell_height,
                "growth_rate": growth_rate,
                "target_y_plus": target_y_plus,
                "reference_reynolds_number": reference_reynolds_number,
                "gmsh_timeout_seconds": gmsh_timeout_seconds,
            }
        )
        if error_response:
            return error_response
        return _model_dump(generate_2d_mesh(params))

    @mcp.tool(name="run_cfd_solver")
    def run_cfd_solver_tool(
        mesh_id: _arg(SolverRunPayload, "mesh_id"),
        velocity: _arg(SolverRunPayload, "velocity"),
        angle_of_attack: _arg(SolverRunPayload, "angle_of_attack"),
        max_iterations: _arg(SolverRunPayload, "max_iterations") = 1000,
        solver_backend: _arg(SolverRunPayload, "solver_backend") = "neuralfoil",
        reynolds_number: _arg(SolverRunPayload, "reynolds_number") = None,
        mach: _arg(SolverRunPayload, "mach") = None,
        kinematic_viscosity: _arg(SolverRunPayload, "kinematic_viscosity") = 1.4207e-05,
        speed_of_sound: _arg(SolverRunPayload, "speed_of_sound") = 340.29,
        n_crit: _arg(SolverRunPayload, "n_crit") = 9.0,
        xtr_upper: _arg(SolverRunPayload, "xtr_upper") = 1.0,
        xtr_lower: _arg(SolverRunPayload, "xtr_lower") = 1.0,
        model_size: _arg(SolverRunPayload, "model_size") = "large",
        include_360_deg_effects: _arg(SolverRunPayload, "include_360_deg_effects") = True,
        turbulence_model: _arg(SolverRunPayload, "turbulence_model") = "RANS",
        cfl_number: _arg(SolverRunPayload, "cfl_number") = 5.0,
        low_mach_prec: _arg(SolverRunPayload, "low_mach_prec") = False,
        convergence_residual: _arg(SolverRunPayload, "convergence_residual") = -6.0,
        su2_timeout_seconds: _arg(SolverRunPayload, "su2_timeout_seconds") = 900,
    ) -> dict[str, Any]:
        """Run NeuralFoil synchronously or submit an SU2 background job from a mesh_id."""
        params, error_response = validate_run_cfd_solver_inputs(
            {
                "mesh_id": mesh_id,
                "velocity": velocity,
                "angle_of_attack": angle_of_attack,
                "max_iterations": max_iterations,
                "solver_backend": solver_backend,
                "reynolds_number": reynolds_number,
                "mach": mach,
                "kinematic_viscosity": kinematic_viscosity,
                "speed_of_sound": speed_of_sound,
                "n_crit": n_crit,
                "xtr_upper": xtr_upper,
                "xtr_lower": xtr_lower,
                "model_size": model_size,
                "include_360_deg_effects": include_360_deg_effects,
                "turbulence_model": turbulence_model,
                "cfl_number": cfl_number,
                "low_mach_prec": low_mach_prec,
                "convergence_residual": convergence_residual,
                "su2_timeout_seconds": su2_timeout_seconds,
            }
        )
        if error_response:
            return error_response
        return _model_dump(run_cfd_solver(params))

    @mcp.tool(name="check_solver_results")
    def check_solver_results_tool(
        job_id: _arg(CheckSolverResultsPayload, "job_id"),
    ) -> dict[str, Any]:
        """Check the current status and coefficients for an existing CFD job."""
        params, error_response = validate_check_solver_results_inputs({"job_id": job_id})
        if error_response:
            return error_response
        return _model_dump(check_solver_results(params))

    @mcp.tool(name="run_airfoil_workflow")
    def run_airfoil_workflow_tool(
        naca_code: _arg(AirfoilWorkflowPayload, "naca_code"),
        velocity: _arg(AirfoilWorkflowPayload, "velocity"),
        angle_of_attack: _arg(AirfoilWorkflowPayload, "angle_of_attack"),
        chord_length: _arg(AirfoilWorkflowPayload, "chord_length") = 1.0,
        n_points_per_side: _arg(AirfoilWorkflowPayload, "n_points_per_side") = 180,
        normalize_geometry: _arg(AirfoilWorkflowPayload, "normalize_geometry") = True,
        domain_size: _arg(AirfoilWorkflowPayload, "domain_size") = 15.0,
        mesh_density: _arg(AirfoilWorkflowPayload, "mesh_density") = "medium",
        mesh_format: _arg(AirfoilWorkflowPayload, "mesh_format") = "placeholder",
        wake_length: _arg(AirfoilWorkflowPayload, "wake_length") = 20.0,
        surface_points: _arg(AirfoilWorkflowPayload, "surface_points") = 240,
        boundary_layer_layers: _arg(AirfoilWorkflowPayload, "boundary_layer_layers") = 0,
        first_cell_height: _arg(AirfoilWorkflowPayload, "first_cell_height") = None,
        growth_rate: _arg(AirfoilWorkflowPayload, "growth_rate") = 1.2,
        target_y_plus: _arg(AirfoilWorkflowPayload, "target_y_plus") = None,
        reference_reynolds_number: _arg(AirfoilWorkflowPayload, "reference_reynolds_number") = None,
        gmsh_timeout_seconds: _arg(AirfoilWorkflowPayload, "gmsh_timeout_seconds") = 120,
        max_iterations: _arg(AirfoilWorkflowPayload, "max_iterations") = 1000,
        solver_backend: _arg(AirfoilWorkflowPayload, "solver_backend") = "neuralfoil",
        reynolds_number: _arg(AirfoilWorkflowPayload, "reynolds_number") = None,
        mach: _arg(AirfoilWorkflowPayload, "mach") = None,
        turbulence_model: _arg(AirfoilWorkflowPayload, "turbulence_model") = "RANS",
        cfl_number: _arg(AirfoilWorkflowPayload, "cfl_number") = 5.0,
        low_mach_prec: _arg(AirfoilWorkflowPayload, "low_mach_prec") = False,
        convergence_residual: _arg(AirfoilWorkflowPayload, "convergence_residual") = -6.0,
        su2_timeout_seconds: _arg(AirfoilWorkflowPayload, "su2_timeout_seconds") = 900,
    ) -> dict[str, Any]:
        """Run geometry, mesh generation, and CFD as one MCP tool call."""
        params, error_response = validate_run_airfoil_workflow_inputs(
            {
                "naca_code": naca_code,
                "velocity": velocity,
                "angle_of_attack": angle_of_attack,
                "chord_length": chord_length,
                "n_points_per_side": n_points_per_side,
                "normalize_geometry": normalize_geometry,
                "domain_size": domain_size,
                "mesh_density": mesh_density,
                "mesh_format": mesh_format,
                "wake_length": wake_length,
                "surface_points": surface_points,
                "boundary_layer_layers": boundary_layer_layers,
                "first_cell_height": first_cell_height,
                "growth_rate": growth_rate,
                "target_y_plus": target_y_plus,
                "reference_reynolds_number": reference_reynolds_number,
                "gmsh_timeout_seconds": gmsh_timeout_seconds,
                "max_iterations": max_iterations,
                "solver_backend": solver_backend,
                "reynolds_number": reynolds_number,
                "mach": mach,
                "turbulence_model": turbulence_model,
                "cfl_number": cfl_number,
                "low_mach_prec": low_mach_prec,
                "convergence_residual": convergence_residual,
                "su2_timeout_seconds": su2_timeout_seconds,
            }
        )
        if error_response:
            return error_response
        return _model_dump(run_airfoil_workflow(params))

    @mcp.tool(name="visualize_cfd_results")
    def visualize_cfd_results_tool(
        job_id: _arg(VisualizeCfdResultsPayload, "job_id"),
        plot_kind: _arg(VisualizeCfdResultsPayload, "plot_kind") = "dashboard",
        alpha_min: _arg(VisualizeCfdResultsPayload, "alpha_min") = -10.0,
        alpha_max: _arg(VisualizeCfdResultsPayload, "alpha_max") = 20.0,
        alpha_points: _arg(VisualizeCfdResultsPayload, "alpha_points") = 31,
        image_format: _arg(VisualizeCfdResultsPayload, "image_format") = "jpeg",
    ) -> dict[str, Any]:
        """Create a visualization artifact for a converged job and return its artifact_id."""
        params, error_response = validate_visualize_cfd_results_inputs(
            {
                "job_id": job_id,
                "plot_kind": plot_kind,
                "alpha_min": alpha_min,
                "alpha_max": alpha_max,
                "alpha_points": alpha_points,
                "image_format": image_format,
            }
        )
        if error_response:
            return _model_dump(error_response)

        response = _model_dump(visualize_cfd_results(params))
        artifact = response.get("artifact")
        if isinstance(artifact, dict) and artifact.get("artifact_id"):
            response.update(_artifact_links(str(artifact["artifact_id"])))
        return response

    @mcp.tool(name="get_visualization_artifact")
    def get_visualization_artifact_tool(artifact_id: str) -> Any:
        """Load a previously generated visualization artifact as an MCP image result."""
        record = load_artifact_record(artifact_id)
        if record is None:
            return {
                "status": "error",
                "message": f"Artifact not found: {artifact_id}",
            }
        if not record.path.is_file():
            return {
                "status": "error",
                "message": f"Artifact file is missing: {record.filename}",
            }
        return Image(path=record.path)

    @mcp.resource(
        "cfd://jobs/{job_id}",
        name="job_status",
        description="Current stored result JSON for a CFD job id.",
    )
    def job_status_resource(job_id: str) -> dict[str, Any]:
        resolved_job_id, job = resolve_job(job_id)
        if resolved_job_id is None or job is None:
            return {
                "status": "failed",
                "message": f"Job not found: {job_id}",
            }
        return {
            "job_id": resolved_job_id,
            "job": job,
        }

    return mcp


mcp = create_mcp_server()


def main() -> None:
    mcp.run()


__all__ = ["main", "mcp"]


if __name__ == "__main__":
    main()
