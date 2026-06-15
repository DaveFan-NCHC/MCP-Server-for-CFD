from __future__ import annotations

from cfd_server.app.validators.visualization import validate_visualize_cfd_results_inputs


def test_validate_visualization_inputs_rejects_blank_job_id() -> None:
    validated, error = validate_visualize_cfd_results_inputs({"job_id": "  "})

    assert validated is None
    assert error is not None
    assert error.model_dump() == {
        "status": "error",
        "summary": (
            "job_id is required. Pass the exact job_id returned by run_cfd_solver "
            "or run_airfoil_workflow."
        ),
        "artifact": None,
    }


def test_validate_visualization_inputs_rejects_invalid_plot_kind() -> None:
    validated, error = validate_visualize_cfd_results_inputs(
        {
            "job_id": "job_123",
            "plot_kind": "streamlines",
        }
    )

    assert validated is None
    assert error is not None
    assert error.model_dump() == {
        "status": "error",
        "summary": (
            "plot_kind must be one of: cp, dashboard, drag_polar, field, mach, "
            "mesh, polar, pressure, summary."
        ),
        "artifact": None,
    }


def test_validate_visualization_inputs_rejects_invalid_alpha_range() -> None:
    validated, error = validate_visualize_cfd_results_inputs(
        {
            "job_id": "job_123",
            "alpha_min": 5.0,
            "alpha_max": 5.0,
        }
    )

    assert validated is None
    assert error is not None
    assert error.model_dump() == {
        "status": "error",
        "summary": "alpha_max must be greater than alpha_min.",
        "artifact": None,
    }
