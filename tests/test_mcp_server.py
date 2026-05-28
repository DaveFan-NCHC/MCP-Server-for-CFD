from __future__ import annotations

import asyncio

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from cfd_server.app.interfaces.http.server import create_app


async def _collect_mcp_state() -> tuple[set[str], object]:
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://127.0.0.1:8000",
        ) as http_client:
            async with streamable_http_client(
                "http://127.0.0.1:8000/mcp/",
                http_client=http_client,
            ) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    result = await session.call_tool(
                        "generate_airfoil_geometry",
                        {"naca_code": "0012", "n_points_per_side": 80},
                    )
                    return {tool.name for tool in tools.tools}, result


async def _list_mcp_tools():
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://127.0.0.1:8000",
        ) as http_client:
            async with streamable_http_client(
                "http://127.0.0.1:8000/mcp/",
                http_client=http_client,
            ) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    return {tool.name: tool for tool in tools.tools}


def test_mcp_server_exposes_workflow_tools() -> None:
    tool_names, _ = asyncio.run(_collect_mcp_state())

    assert {
        "generate_airfoil_geometry",
        "generate_2d_mesh",
        "run_cfd_solver",
        "check_solver_results",
        "run_airfoil_workflow",
        "visualize_cfd_results",
        "get_visualization_artifact",
    }.issubset(tool_names)


def test_mcp_generate_airfoil_geometry_runs_successfully() -> None:
    _, result = asyncio.run(_collect_mcp_state())

    assert result.isError is False
    assert result.structuredContent is not None
    assert result.structuredContent["status"] == "success"
    assert result.structuredContent["geometry_id"].startswith("geom_")


def test_mcp_tool_schema_is_flat_and_described() -> None:
    tools = asyncio.run(_list_mcp_tools())

    geometry_tool = tools["generate_airfoil_geometry"]
    properties = geometry_tool.inputSchema["properties"]

    assert "payload" not in properties
    assert properties["naca_code"]["description"]
    assert "NACA" in properties["naca_code"]["description"]

    workflow_tool = tools["run_airfoil_workflow"]
    workflow_properties = workflow_tool.inputSchema["properties"]

    assert "payload" not in workflow_properties
    assert "n_crit" not in workflow_properties
    assert workflow_properties["solver_backend"]["description"]
