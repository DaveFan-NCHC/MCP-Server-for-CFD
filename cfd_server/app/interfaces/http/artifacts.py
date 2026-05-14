from __future__ import annotations

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response

from cfd_server.core.artifacts import load_artifact_record


def register_artifact_routes(mcp) -> None:
    @mcp.custom_route(
        "/artifacts/{artifact_id}",
        methods=["GET"],
        name="download_artifact",
        include_in_schema=False,
    )
    async def download_artifact(request: Request) -> Response:
        artifact_id = str(request.path_params["artifact_id"])
        record = load_artifact_record(artifact_id)
        if record is None:
            return JSONResponse(
                {"status": "error", "message": f"Artifact not found: {artifact_id}"},
                status_code=404,
            )

        if not record.path.is_file():
            return JSONResponse(
                {
                    "status": "error",
                    "message": f"Artifact file is missing: {record.filename}",
                },
                status_code=404,
            )

        return FileResponse(
            record.path,
            media_type=record.mime_type,
            filename=record.filename,
        )
