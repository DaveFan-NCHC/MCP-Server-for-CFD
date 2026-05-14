from __future__ import annotations

from pathlib import Path


def test_artifact_download_endpoint_serves_saved_files(
    workflow_results: dict,
    artifact_client,
) -> None:
    dashboard_artifact = workflow_results["visualizations"]["dashboard"]["artifact"]
    png_artifact = workflow_results["visualization_png"]["artifact"]

    for artifact in [dashboard_artifact, png_artifact]:
        response = artifact_client.get(artifact["download_url"])
        assert response.status_code == 200, artifact
        assert response.headers["content-type"].startswith(artifact["mimeType"]), artifact
        assert artifact["filename"] in response.headers.get("content-disposition", ""), artifact
        assert response.content == Path(artifact["file_path"]).read_bytes(), artifact
