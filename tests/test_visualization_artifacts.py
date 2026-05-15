from __future__ import annotations

from pathlib import Path


def test_visualization_artifacts_are_persisted(workflow_results: dict) -> None:
    expected_plot_kinds = {"summary", "cp", "polar", "drag_polar", "mesh", "dashboard"}
    assert set(workflow_results["visualizations"]) == expected_plot_kinds

    for plot_kind, visualization in workflow_results["visualizations"].items():
        assert visualization["status"] == "success", (plot_kind, visualization)
        assert visualization["summary"], (plot_kind, visualization)
        artifact = visualization["artifact"]
        assert artifact is not None, (plot_kind, visualization)
        assert artifact["mimeType"] == "image/jpeg", (plot_kind, artifact)
        assert artifact["preview_url"] == f"/artifacts/{artifact['artifact_id']}"
        assert artifact["download_url"] == (
            f"/artifacts/{artifact['artifact_id']}/download"
        )
        artifact_path = Path(artifact["file_path"])
        assert artifact_path.is_file(), (plot_kind, artifact)
        assert artifact_path.name == artifact["filename"], (plot_kind, artifact)
        assert artifact["size_bytes"] == artifact_path.stat().st_size, (plot_kind, artifact)


def test_visualization_can_switch_to_png(workflow_results: dict) -> None:
    visualization = workflow_results["visualization_png"]
    assert visualization["status"] == "success"
    artifact = visualization["artifact"]
    assert artifact is not None
    assert artifact["mimeType"] == "image/png"
    artifact_path = Path(artifact["file_path"])
    assert artifact_path.is_file()
    assert artifact_path.suffix == ".png"
