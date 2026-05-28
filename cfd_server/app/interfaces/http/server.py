from __future__ import annotations

from contextlib import asynccontextmanager

import uvicorn
from fastapi import APIRouter, FastAPI

from cfd_server.app.interfaces.http.artifacts import router as artifacts_router
from cfd_server.app.interfaces.mcp.server import create_mcp_server
from cfd_server.app.interfaces.http.schemas import (
    Generate2DMeshRequest,
    GenerateAirfoilGeometryRequest,
    RunAirfoilWorkflowRequest,
    RunCfdSolverRequest,
    VisualizeCfdResultsRequest,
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
from cfd_server.app.services.visualization_service import visualize_cfd_results
from cfd_server.app.services.workflow_service import (
    check_solver_results,
    generate_2d_mesh,
    generate_airfoil_geometry,
    run_airfoil_workflow,
    run_cfd_solver,
)
from cfd_server.models.visualization import VisualizationResponse
from cfd_server.models.workflow import (
    GeometryServiceResponse,
    MeshServiceResponse,
    SolverResponse,
    WorkflowErrorResponse,
    WorkflowRunResponse,
)


api_router = APIRouter(prefix="/api", tags=["cfd"])


@api_router.post(
    "/geometry/airfoil",
    response_model=GeometryServiceResponse,
    response_description=(
        "Airfoil geometry generation result, including a geometry id on success "
        "or an error message."
    ),
)
def create_airfoil_geometry(payload: GenerateAirfoilGeometryRequest) -> GeometryServiceResponse:
    params, error_response = validate_generate_airfoil_geometry_inputs(payload)
    if error_response:
        return WorkflowErrorResponse.model_validate(error_response)
    return generate_airfoil_geometry(params)


@api_router.post(
    "/meshes/2d",
    response_model=MeshServiceResponse,
    response_description=(
        "2D mesh generation result, including a mesh id and mesh metadata on "
        "success or an error message."
    ),
)
def create_2d_mesh(payload: Generate2DMeshRequest) -> MeshServiceResponse:
    params, error_response = validate_generate_2d_mesh_inputs(payload)
    if error_response:
        return WorkflowErrorResponse.model_validate(error_response)
    return generate_2d_mesh(params)


@api_router.post(
    "/solver/run",
    response_model=SolverResponse,
    response_description=(
        "NeuralFoil result or SU2 background job submission, including job metadata "
        "or an error message."
    ),
)
def run_solver(payload: RunCfdSolverRequest) -> SolverResponse:
    params, error_response = validate_run_cfd_solver_inputs(payload)
    if error_response:
        return SolverResponse.model_validate(error_response)
    return run_cfd_solver(params)


@api_router.get(
    "/solver/results/{job_id}",
    response_model=SolverResponse,
    response_description=(
        "Stored solver status/result for the requested job, or an error message if "
        "the job cannot be found."
    ),
)
def get_solver_results(job_id: str) -> SolverResponse:
    params, error_response = validate_check_solver_results_inputs({"job_id": job_id})
    if error_response:
        return SolverResponse.model_validate(error_response)
    return check_solver_results(params)


@api_router.post(
    "/workflow/airfoil",
    response_model=WorkflowRunResponse | WorkflowErrorResponse,
    response_description=(
        "End-to-end airfoil workflow result, including geometry, mesh, and either "
        "solver output or SU2 job submission."
    ),
)
def run_airfoil_workflow_endpoint(
    payload: RunAirfoilWorkflowRequest,
) -> WorkflowRunResponse | WorkflowErrorResponse:
    params, error_response = validate_run_airfoil_workflow_inputs(payload)
    if error_response:
        return WorkflowErrorResponse.model_validate(error_response)
    return run_airfoil_workflow(params)


@api_router.post(
    "/visualizations",
    response_model=VisualizationResponse,
    response_description=(
        "Visualization generation result, including artifact metadata on success "
        "or an error summary."
    ),
)
def create_visualization(
    payload: VisualizeCfdResultsRequest,
) -> VisualizationResponse:
    params, error_response = validate_visualize_cfd_results_inputs(payload)
    if error_response:
        return error_response
    return visualize_cfd_results(params)


def create_app() -> FastAPI:
    cfd_mcp = create_mcp_server()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with cfd_mcp.session_manager.run():
            yield

    app = FastAPI(
        title="CFD Server",
        description=(
            "HTTP API for airfoil geometry generation, mesh generation, CFD runs, "
            "result lookup, and visualization artifacts."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.cfd_mcp = cfd_mcp

    @app.get(
        "/",
        tags=["system"],
        response_description="Service metadata and documentation URLs.",
    )
    def read_root() -> dict[str, str]:
        return {
            "service": "cfd-server",
            "status": "ok",
            "docs_url": "/docs",
            "openapi_url": "/openapi.json",
        }

    @app.get(
        "/healthz",
        tags=["system"],
        response_description="Service health status.",
    )
    def read_health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(api_router)
    app.include_router(artifacts_router)
    app.mount("/mcp", cfd_mcp.streamable_http_app())
    return app


app = create_app()


def main() -> None:
    uvicorn.run(app, host="0.0.0.0", port=8765)


__all__ = ["api_router", "app", "create_app", "main"]
