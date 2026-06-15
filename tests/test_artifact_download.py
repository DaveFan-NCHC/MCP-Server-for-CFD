from __future__ import annotations

from cfd_server.core.artifacts import load_artifact_record


def test_artifact_endpoints_serve_saved_files(
    workflow_results: dict,
    artifact_client,
) -> None:
    dashboard_artifact = workflow_results["visualizations"]["dashboard"]["artifact"]
    png_artifact = workflow_results["visualization_png"]["artifact"]

    for artifact in [dashboard_artifact, png_artifact]:
        artifact_record = load_artifact_record(artifact["artifact_id"])
        assert artifact_record is not None, artifact

        preview_response = artifact_client.get(f"/artifacts/{artifact['artifact_id']}")
        assert preview_response.status_code == 200, artifact
        assert preview_response.headers["content-type"].startswith(
            artifact["mimeType"]
        ), artifact
        assert preview_response.headers["content-disposition"].startswith("inline;")
        assert artifact["filename"] in preview_response.headers.get(
            "content-disposition",
            "",
        ), artifact
        assert preview_response.content == artifact_record.path.read_bytes()

        download_response = artifact_client.get(
            f"/artifacts/{artifact['artifact_id']}/download"
        )
        assert download_response.status_code == 200, artifact
        assert download_response.headers["content-type"].startswith(
            artifact["mimeType"]
        ), artifact
        assert download_response.headers["content-disposition"].startswith(
            "attachment;"
        )
        assert artifact["filename"] in download_response.headers.get(
            "content-disposition",
            "",
        ), artifact
        assert download_response.content == artifact_record.path.read_bytes()
