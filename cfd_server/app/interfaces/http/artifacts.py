from __future__ import annotations

from fastapi import APIRouter
from starlette.responses import FileResponse, JSONResponse, Response

from cfd_server.core.artifacts import load_artifact_record


router = APIRouter(tags=["artifacts"])


def _artifact_response(
    artifact_id: str,
    *,
    content_disposition_type: str,
) -> Response:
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
        content_disposition_type=content_disposition_type,
    )


@router.get(
    "/artifacts/{artifact_id}",
    name="preview_artifact",
    response_class=FileResponse,
    responses={
        200: {
            "description": "Visualization artifact file rendered inline by the browser.",
            "content": {
                "image/jpeg": {},
                "image/png": {},
                "application/octet-stream": {},
            },
        },
        404: {"description": "Artifact record or file was not found."},
    },
)
async def preview_artifact(artifact_id: str) -> Response:
    return _artifact_response(artifact_id, content_disposition_type="inline")


@router.get(
    "/artifacts/{artifact_id}/download",
    name="download_artifact",
    response_class=FileResponse,
    responses={
        200: {
            "description": "Visualization artifact file returned as a download.",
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
    return _artifact_response(artifact_id, content_disposition_type="attachment")
