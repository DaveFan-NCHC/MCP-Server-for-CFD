from __future__ import annotations

from cfd_server.core.artifacts import load_artifact_record


def test_visualization_artifacts_are_persisted(workflow_results: dict) -> None:
    expected_plot_kinds = {"summary", "cp", "polar", "drag_polar", "mesh", "dashboard"}
    assert set(workflow_results["visualizations"]) == expected_plot_kinds

    for plot_kind, visualization in workflow_results["visualizations"].items():
        assert visualization["status"] == "success", (plot_kind, visualization)
        assert visualization["summary"], (plot_kind, visualization)
        artifact = visualization["artifact"]
        assert artifact is not None, (plot_kind, visualization)
        assert artifact["mimeType"] == "image/jpeg", (plot_kind, artifact)
        assert "preview_url" not in artifact
        assert "download_url" not in artifact
        assert "file_path" not in artifact
        artifact_record = load_artifact_record(artifact["artifact_id"])
        assert artifact_record is not None, (plot_kind, artifact)
        assert artifact_record.path.is_file(), (plot_kind, artifact)
        assert artifact_record.path.name == artifact["filename"], (plot_kind, artifact)
        assert artifact["size_bytes"] == artifact_record.path.stat().st_size, (
            plot_kind,
            artifact,
        )


def test_visualization_can_switch_to_png(workflow_results: dict) -> None:
    visualization = workflow_results["visualization_png"]
    assert visualization["status"] == "success"
    artifact = visualization["artifact"]
    assert artifact is not None
    assert artifact["mimeType"] == "image/png"
    assert "file_path" not in artifact
    artifact_record = load_artifact_record(artifact["artifact_id"])
    assert artifact_record is not None
    assert artifact_record.path.is_file()
    assert artifact_record.path.suffix == ".png"
