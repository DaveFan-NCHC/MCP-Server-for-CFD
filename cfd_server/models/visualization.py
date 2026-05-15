from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class VisualizationArtifact(BaseModel):
    artifact_id: str
    filename: str
    mimeType: str
    preview_url: str
    download_url: str
    file_path: str
    size_bytes: int


class VisualizationResponse(BaseModel):
    status: Literal["success", "error"]
    summary: str
    artifact: VisualizationArtifact | None = None
