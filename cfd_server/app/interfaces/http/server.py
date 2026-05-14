from __future__ import annotations

from typing import Any

import uvicorn
from fastapi import APIRouter, FastAPI

from cfd_server.app.interfaces.http.artifacts import router as artifacts_router
from cfd_server.app.interfaces.http.schemas import (
    Generate2DMeshRequest,
    GenerateAirfoilGeometryRequest,
    RunAirfoilWorkflowRequest,
    RunCfdSolverRequest,
    VisualizeCfdResultsRequest,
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


api_router = APIRouter(prefix="/api", tags=["cfd"])


@api_router.post("/geometry/airfoil")
def create_airfoil_geometry(payload: GenerateAirfoilGeometryRequest) -> dict[str, Any]:
    return generate_airfoil_geometry(**payload.model_dump())


@api_router.post("/meshes/2d")
def create_2d_mesh(payload: Generate2DMeshRequest) -> dict[str, Any]:
    return generate_2d_mesh(**payload.model_dump())


@api_router.post("/solver/run")
def run_solver(payload: RunCfdSolverRequest) -> dict[str, Any]:
    return run_cfd_solver(**payload.model_dump())


@api_router.get("/solver/results/{job_id}")
def get_solver_results(job_id: str) -> dict[str, Any]:
    return check_solver_results(job_id=job_id)


@api_router.post("/workflow/airfoil")
def run_airfoil_workflow_endpoint(
    payload: RunAirfoilWorkflowRequest,
) -> dict[str, Any]:
    return run_airfoil_workflow(**payload.model_dump())


@api_router.post("/visualizations", response_model=VisualizationResponse)
def create_visualization(
    payload: VisualizeCfdResultsRequest,
) -> VisualizationResponse:
    return visualize_cfd_results(**payload.model_dump())


def create_app() -> FastAPI:
    app = FastAPI(
        title="CFD Server",
        description=(
            "HTTP API for airfoil geometry generation, mesh generation, CFD runs, "
            "result lookup, and visualization artifacts."
        ),
        version="0.1.0",
    )

    @app.get("/", tags=["system"])
    def read_root() -> dict[str, str]:
        return {
            "service": "cfd-server",
            "status": "ok",
            "docs_url": "/docs",
            "openapi_url": "/openapi.json",
        }

    @app.get("/healthz", tags=["system"])
    def read_health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(api_router)
    app.include_router(artifacts_router)
    return app


app = create_app()


def main() -> None:
    uvicorn.run(app, host="0.0.0.0", port=8765)


__all__ = ["api_router", "app", "create_app", "main"]
