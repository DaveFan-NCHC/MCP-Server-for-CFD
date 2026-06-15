from __future__ import annotations

from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from cfd_server.app.interfaces.http.artifacts import router as artifacts_router
from cfd_server.app.interfaces.http.server import api_router
from cfd_server.app.interfaces.mcp.server import create_mcp_server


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


__all__ = ["app", "create_app", "main"]
