from __future__ import annotations

from pathlib import Path
from typing import Literal

from cfd_server.core.artifacts import (
    artifact_download_url,
    artifact_preview_url,
    create_artifact_record,
)
from cfd_server.core.storage import mesh_metadata, resolve_in_workspace, resolve_job
from cfd_server.core.validation import finite_float, int_in_range, member
from cfd_server.models.visualization import VisualizationArtifact, VisualizationResponse
from cfd_server.visualization.mesh import render_mesh_preview
from cfd_server.visualization.plotting import (
    encode_image_bytes,
    render_visualization,
    stitch_png_images,
)


VALID_PLOT_KINDS = {
    "dashboard",
    "cp",
    "polar",
    "drag_polar",
    "summary",
    "mesh",
    "field",
    "mach",
    "pressure",
}


def _resolve_mesh_path_from_job(job: dict) -> Path | None:
    mesh_file = str(job.get("source_mesh_file") or job.get("mesh_file") or "")
    suffix = Path(mesh_file).suffix
    if suffix:
        mesh_path = resolve_in_workspace(mesh_file, suffix=suffix)
        if mesh_path is not None:
            return mesh_path
    for candidate_suffix in (".su2", ".msh"):
        mesh_path = resolve_in_workspace(mesh_file, suffix=candidate_suffix)
        if mesh_path is not None:
            return mesh_path
    return None


def _mesh_preview_bytes_from_job(job: dict) -> bytes:
    mesh_path = _resolve_mesh_path_from_job(job)
    if mesh_path is None:
        raise FileNotFoundError(f"Mesh not found for job: {job.get('mesh_file')}")

    meta = job.get("mesh_metadata")
    if not isinstance(meta, dict):
        meta = mesh_metadata(mesh_path) or {}

    image_file = str(job.get("mesh_image_file") or meta.get("mesh_image_file") or "")
    image_path = resolve_in_workspace(image_file, suffix=".png") if image_file else None
    if image_path is not None:
        return image_path.read_bytes()

    mesh_format = str(meta.get("mesh_format") or mesh_path.suffix.lstrip(".") or "")
    if mesh_format == "msh":
        mesh_format = "placeholder"

    geometry_file = str(meta.get("geometry_file") or "")
    geometry_path = resolve_in_workspace(geometry_file, suffix=".dat")
    if geometry_path is None and mesh_format != "su2":
        raise FileNotFoundError(
            "Mesh preview image is missing and geometry metadata is unavailable."
        )

    output_path = mesh_path.with_suffix(".png")
    render_mesh_preview(
        mesh_file=mesh_path,
        geometry_file=geometry_path or mesh_path,
        output_file=output_path,
        naca_code=str(meta.get("naca_code") or job.get("naca_code")),
        chord_length=float(meta.get("chord_length") or job.get("chord_length", 1.0)),
        domain_size=float(meta.get("domain_size") or 15.0),
        mesh_density=str(meta.get("mesh_density") or "unknown"),
        mesh_format=mesh_format,
    )
    return output_path.read_bytes()


def _error_response(message: str) -> VisualizationResponse:
    return VisualizationResponse(status="error", summary=message, artifact=None)


def _success_response(summary: str, artifact) -> VisualizationResponse:
    return VisualizationResponse(
        status="success",
        summary=summary,
        artifact=VisualizationArtifact(
            artifact_id=artifact.artifact_id,
            filename=artifact.filename,
            mimeType=artifact.mime_type,
            preview_url=artifact_preview_url(artifact.artifact_id),
            download_url=artifact_download_url(artifact.artifact_id),
            file_path=artifact.file_path,
            size_bytes=artifact.size_bytes,
        ),
    )


def visualize_cfd_results(
    job_id: str = "",
    plot_kind: Literal[
        "dashboard",
        "cp",
        "polar",
        "drag_polar",
        "summary",
        "mesh",
        "field",
        "mach",
        "pressure",
    ] = "dashboard",
    alpha_min: float = -10.0,
    alpha_max: float = 20.0,
    alpha_points: int = 31,
    image_format: Literal["png", "jpeg"] = "jpeg",
) -> VisualizationResponse:
    """Render visualization metadata for a CFD job.

    The actual image artifact is written to disk and exposed through a download URL.
    The JSON response stays small so large image payloads do not enter the API body.
    """
    if plot_kind not in VALID_PLOT_KINDS:
        allowed = ", ".join(sorted(VALID_PLOT_KINDS))
        return _error_response(f"plot_kind must be one of: {allowed}.")

    alpha_min, validation_error = finite_float(alpha_min, "alpha_min")
    if validation_error:
        return _error_response(validation_error)

    alpha_max, validation_error = finite_float(alpha_max, "alpha_max")
    if validation_error:
        return _error_response(validation_error)

    if alpha_max <= alpha_min:
        return _error_response("alpha_max must be greater than alpha_min.")

    alpha_points, validation_error = int_in_range(
        alpha_points,
        "alpha_points",
        min_value=2,
        max_value=361,
    )
    if validation_error:
        return _error_response(validation_error)

    image_format, validation_error = member(
        image_format,
        "image_format",
        {"png", "jpeg"},
    )
    if validation_error:
        return _error_response(validation_error)

    if not str(job_id).strip():
        return _error_response(
            "job_id is required. Pass the exact job_id returned by run_cfd_solver "
            "or run_airfoil_workflow."
        )

    resolved_job_id, job = resolve_job(job_id)
    if resolved_job_id is None or job is None:
        return _error_response(f"job not found: {job_id}.")

    if job.get("solver_backend") == "su2" and plot_kind in {"polar", "drag_polar"}:
        return _error_response(
            "SU2 visualization does not run polar sweeps yet. Use plot_kind='cp', "
            "'field', 'mach', 'pressure', 'mesh', 'dashboard', or 'summary'."
        )

    if job.get("solver_backend") != "su2" and plot_kind in {"field", "mach", "pressure"}:
        return _error_response(
            "field, mach, and pressure plots require SU2 volume output. Use "
            "plot_kind='cp', 'polar', 'drag_polar', 'mesh', 'dashboard', or "
            "'summary' for NeuralFoil jobs."
        )

    try:
        if plot_kind == "mesh":
            summary = (
                f"Successfully generated 'mesh' plot for job {resolved_job_id} (NACA{job['naca_code']}, "
                f" next using `/artifacts/{{artifact_id}}` to get the artifact image. )."
            )
            png_bytes = _mesh_preview_bytes_from_job(job)
        else:
            summary, png_bytes = render_visualization(
                resolved_job_id,
                job,
                plot_kind,
                alpha_min=alpha_min,
                alpha_max=alpha_max,
                alpha_points=alpha_points,
            )
            if plot_kind == "dashboard":
                mesh_png_bytes = _mesh_preview_bytes_from_job(job)
                png_bytes = stitch_png_images([png_bytes, mesh_png_bytes])
    except Exception as exc:
        return _error_response(
            f"failed to render plot for job {resolved_job_id}: {exc}"
        )

    try:
        encoded_bytes, mime_type = encode_image_bytes(
            png_bytes,
            output_format=image_format,
            input_format="png",
        )
        artifact = create_artifact_record(
            job_id=resolved_job_id,
            plot_kind=plot_kind,
            image_format=image_format,
            mime_type=mime_type,
            data=encoded_bytes,
        )
    except Exception as exc:
        return _error_response(
            f"failed to persist {image_format} artifact for job {resolved_job_id}: {exc}"
        )

    return _success_response(summary, artifact)
