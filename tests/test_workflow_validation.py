from __future__ import annotations

from cfd_server.app.validators.workflow import (
    validate_check_solver_results_inputs,
    validate_generate_2d_mesh_inputs,
    validate_generate_airfoil_geometry_inputs,
    validate_geometry_metadata,
    validate_mesh_metadata,
    validate_run_airfoil_workflow_inputs,
    validate_run_cfd_solver_inputs,
)


def test_validate_generate_airfoil_geometry_inputs_rejects_invalid_naca() -> None:
    validated, error = validate_generate_airfoil_geometry_inputs({"naca_code": "63-412"})

    assert validated is None
    assert error == {
        "status": "error",
        "message": (
            "NACA 6-series airfoils are not supported yet. "
            "Use a supported 4/5-digit NACA code such as '0012', '2412', or '23012'."
        ),
    }


def test_validate_generate_airfoil_geometry_inputs_rejects_out_of_range_points() -> None:
    validated, error = validate_generate_airfoil_geometry_inputs(
        {
            "naca_code": "0012",
            "chord_length": 1.0,
            "n_points_per_side": 10,
        }
    )

    assert validated is None
    assert error == {
        "status": "error",
        "message": "n_points_per_side must be >= 20.",
    }


def test_validate_generate_2d_mesh_inputs_rejects_invalid_mesh_density() -> None:
    validated, error = validate_generate_2d_mesh_inputs(
        {
            "geometry_id": "geom_123",
            "mesh_density": "ultra",
        }
    )

    assert validated is None
    assert error == {
        "status": "error",
        "message": "mesh_density must be one of: coarse, medium, fine.",
    }


def test_validate_generate_2d_mesh_inputs_rejects_growth_rate_not_above_one() -> None:
    validated, error = validate_generate_2d_mesh_inputs(
        {
            "geometry_id": "geom_123",
            "growth_rate": 1.0,
        }
    )

    assert validated is None
    assert error == {
        "status": "error",
        "message": "growth_rate must be > 1.0.",
    }


def test_validate_generate_2d_mesh_inputs_requires_reynolds_for_target_y_plus() -> None:
    validated, error = validate_generate_2d_mesh_inputs(
        {
            "geometry_id": "geom_123",
            "mesh_format": "su2",
            "boundary_layer_layers": 30,
            "target_y_plus": 1.0,
            "first_cell_height": None,
            "reference_reynolds_number": None,
        }
    )

    assert validated is None
    assert error == {
        "status": "error",
        "message": (
            "target_y_plus requires reference_reynolds_number when "
            "first_cell_height is not provided for a Gmsh boundary-layer mesh."
        ),
    }


def test_validate_run_cfd_solver_inputs_rejects_invalid_solver_backend() -> None:
    validated, error = validate_run_cfd_solver_inputs(
        {
            "mesh_id": "mesh_123",
            "velocity": 10.0,
            "angle_of_attack": 2.0,
            "solver_backend": "openfoam",
        }
    )

    assert validated is None
    assert error == {
        "status": "error",
        "message": "solver_backend must be one of: neuralfoil, su2.",
    }


def test_validate_run_cfd_solver_inputs_normalizes_turbulence_model() -> None:
    validated, error = validate_run_cfd_solver_inputs(
        {
            "mesh_id": "mesh_123",
            "velocity": 10.0,
            "angle_of_attack": 2.0,
            "turbulence_model": "navier_stokes",
        }
    )

    assert error is None
    assert validated is not None
    assert validated.turbulence_model == "NAVIER_STOKES"


def test_validate_run_cfd_solver_inputs_rejects_fraction_out_of_range() -> None:
    validated, error = validate_run_cfd_solver_inputs(
        {
            "mesh_id": "mesh_123",
            "velocity": 10.0,
            "angle_of_attack": 2.0,
            "xtr_upper": 1.1,
        }
    )

    assert validated is None
    assert error == {
        "status": "error",
        "message": "xtr_upper must be <= 1.0.",
    }


def test_validate_run_cfd_solver_inputs_rejects_explicit_mach_above_limit() -> None:
    validated, error = validate_run_cfd_solver_inputs(
        {
            "mesh_id": "mesh_123",
            "velocity": 10.0,
            "angle_of_attack": 2.0,
            "solver_backend": "neuralfoil",
            "mach": 0.8,
        }
    )

    assert validated is None
    assert error == {
        "status": "error",
        "message": "mach must be < 0.8.",
    }


def test_validate_run_cfd_solver_inputs_rejects_computed_mach_above_limit() -> None:
    validated, error = validate_run_cfd_solver_inputs(
        {
            "mesh_id": "mesh_123",
            "velocity": 400.0,
            "angle_of_attack": 2.0,
            "solver_backend": "neuralfoil",
            "speed_of_sound": 343.0,
        }
    )

    assert validated is None
    assert error == {
        "status": "error",
        "message": (
            "Mach is outside this NeuralFoil PoC's supported range: "
            "Mach must be < 0.8 (got 1.166)."
        ),
    }


def test_validate_run_airfoil_workflow_inputs_normalizes_mesh_format_for_su2() -> None:
    validated, error = validate_run_airfoil_workflow_inputs(
        {
            "naca_code": "0012",
            "velocity": 10.0,
            "angle_of_attack": 2.0,
            "solver_backend": "su2",
            "mesh_format": "placeholder",
        }
    )

    assert error is None
    assert validated is not None
    assert validated.solver_backend == "su2"
    assert validated.mesh_format == "su2"


def test_validate_geometry_metadata_rejects_invalid_naca() -> None:
    validated, error = validate_geometry_metadata(
        {"naca_code": "bad", "chord_length": 1.0},
        source_name="airfoil.dat",
    )

    assert validated is None
    assert error == {
        "status": "error",
        "message": "Could not infer a valid NACA code from airfoil.dat.",
    }


def test_validate_mesh_metadata_rejects_invalid_chord_length() -> None:
    validated, error = validate_mesh_metadata(
        {"naca_code": "0012", "chord_length": 0.0}
    )

    assert validated is None
    assert error == {
        "status": "error",
        "message": "Invalid mesh metadata: chord_length must be > 0.0.",
    }


def test_validate_check_solver_results_inputs_rejects_blank_job_id() -> None:
    validated, error = validate_check_solver_results_inputs({"job_id": "  "})

    assert validated is None
    assert error == {
        "status": "error",
        "message": (
            "job_id is required. Pass the exact job_id returned by "
            "run_cfd_solver or run_airfoil_workflow."
        ),
    }
