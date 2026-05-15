from __future__ import annotations

from fastapi import APIRouter
from starlette.responses import FileResponse, JSONResponse, Response

from cfd_server.core.artifacts import load_artifact_record


router = APIRouter(tags=["artifacts"])


@router.get(
    "/artifacts/{artifact_id}",
    name="download_artifact",
    response_class=FileResponse,
    responses={
        200: {
            "description": "Visualization artifact file.",
            "content": {
                "image/jpeg": {},
                "image/png": {},
                "application/octet-stream": {},
            },
        },
        404: {"description": "Artifact record or file was not found."},
    },
)
async def download_artifact(artifact_id: str) -> Response:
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
