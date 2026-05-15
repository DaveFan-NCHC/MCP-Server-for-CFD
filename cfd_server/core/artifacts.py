from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from cfd_server.core.config import WORKSPACE
from cfd_server.core.storage import read_json, write_json


ARTIFACT_REGISTRY_DIR = WORKSPACE / "_artifacts"
ARTIFACT_REGISTRY_DIR.mkdir(parents=True, exist_ok=True)


class ArtifactRecord(BaseModel):
    artifact_id: str
    job_id: str
    plot_kind: str
    image_format: str
    filename: str
    file_path: str
    mime_type: str
    size_bytes: int
    created_at: str

    @property
    def path(self) -> Path:
        return Path(self.file_path)


def artifact_preview_url(artifact_id: str) -> str:
    return f"/artifacts/{artifact_id}"


def artifact_download_url(artifact_id: str) -> str:
    return f"/artifacts/{artifact_id}/download"


def artifact_registry_path(artifact_id: str) -> Path:
    return ARTIFACT_REGISTRY_DIR / f"{artifact_id}.json"


def artifact_output_dir(job_id: str) -> Path:
    output_dir = WORKSPACE / f"job_{job_id}" / "artifacts"
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def load_artifact_record(artifact_id: str) -> ArtifactRecord | None:
    path = artifact_registry_path(artifact_id)
    if not path.is_file():
        return None
    try:
        return ArtifactRecord.model_validate(read_json(path))
    except Exception:
        return None


def create_artifact_record(
    *,
    job_id: str,
    plot_kind: str,
    image_format: str,
    mime_type: str,
    data: bytes,
) -> ArtifactRecord:
    artifact_id = f"vis_{uuid.uuid4().hex[:12]}"
    normalized_format = "jpg" if image_format == "jpeg" else image_format
    filename = f"{plot_kind}_{artifact_id}.{normalized_format}"
    output_path = artifact_output_dir(job_id) / filename
    output_path.write_bytes(data)

    record = ArtifactRecord(
        artifact_id=artifact_id,
        job_id=job_id,
        plot_kind=plot_kind,
        image_format=image_format,
        filename=filename,
        file_path=str(output_path),
        mime_type=mime_type,
        size_bytes=output_path.stat().st_size,
        created_at=datetime.now(UTC).isoformat(),
    )
    write_json(artifact_registry_path(artifact_id), record.model_dump(mode="json"))
    return record
