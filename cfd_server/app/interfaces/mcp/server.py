from __future__ import annotations

import sys

from mcp.server.fastmcp import FastMCP

from cfd_server.app.interfaces.http.artifacts import register_artifact_routes
from cfd_server.app.services.visualization_service import visualize_cfd_results
from cfd_server.app.services.workflow_service import (
    check_solver_results,
    generate_2d_mesh,
    generate_airfoil_geometry,
    run_airfoil_workflow,
    run_cfd_solver,
)


mcp = FastMCP("cfd-server", host="0.0.0.0", port=8765)

mcp.add_tool(generate_airfoil_geometry)
mcp.add_tool(generate_2d_mesh)
mcp.add_tool(run_cfd_solver)
mcp.add_tool(check_solver_results)
mcp.add_tool(run_airfoil_workflow)
mcp.add_tool(visualize_cfd_results, structured_output=True)

register_artifact_routes(mcp)


def main() -> None:
    transport = sys.argv[1] if len(sys.argv) > 1 else "streamable-http"
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
