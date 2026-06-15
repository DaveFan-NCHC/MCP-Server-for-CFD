from __future__ import annotations

import time
import uuid
from pathlib import Path
from threading import Event

from cfd_server.app.services import workflow_service
from cfd_server.core.config import WORKSPACE
from cfd_server.core.storage import (
    mesh_metadata_path,
    register_mesh,
    write_json,
)
from cfd_server.models.workflow import CheckSolverResultsParams, SolverRunParams


def _register_su2_mesh() -> str:
    mesh_id = f"async_su2_{uuid.uuid4().hex[:8]}"
    mesh_dir = WORKSPACE / "_test_meshes" / mesh_id
    mesh_dir.mkdir(parents=True, exist_ok=True)
    mesh_path = mesh_dir / f"{mesh_id}.su2"
    mesh_path.write_text("% synthetic SU2 mesh for async submission tests\n", encoding="utf-8")
    write_json(
        mesh_metadata_path(mesh_path),
        {
            "mesh_id": mesh_id,
            "mesh_file": str(mesh_path),
            "geometry_id": f"geom_{mesh_id}",
            "naca_code": "0012",
            "chord_length": 1.0,
            "mesh_density": "coarse",
            "solver_effective": True,
        },
    )
    register_mesh(mesh_id, mesh_path)
    return mesh_id


def test_su2_solver_submission_runs_in_background(monkeypatch) -> None:
    started = Event()
    release = Event()

    def fake_run_su2_case(*, work_dir: Path, **_kwargs):
        started.set()
        assert release.wait(timeout=5)
        return {
            "status": "converged",
            "solver_backend": "su2",
            "is_converged": True,
            "cl": 0.42,
            "cd": 0.012,
            "cm": -0.03,
            "working_dir": str(work_dir),
            "config_file": str(work_dir / "case.cfg"),
            "mesh_file": str(work_dir / "mesh.su2"),
            "stdout_log": str(work_dir / "su2_stdout.log"),
            "stderr_log": str(work_dir / "su2_stderr.log"),
            "volume_file": None,
            "surface_file": None,
        }

    monkeypatch.setattr(workflow_service, "run_su2_case", fake_run_su2_case)

    submitted = workflow_service.run_cfd_solver(
        SolverRunParams(
            mesh_id=_register_su2_mesh(),
            velocity=30.0,
            angle_of_attack=5.0,
            solver_backend="su2",
            max_iterations=5,
        )
    )

    assert submitted.status == "submitted"
    assert submitted.job_id
    assert submitted.is_converged is False
    assert started.wait(timeout=5)

    running = workflow_service.check_solver_results(
        CheckSolverResultsParams(job_id=submitted.job_id)
    )
    assert running.status == "running"
    assert running.is_converged is False
    assert running.cl is None

    release.set()
    for _ in range(50):
        completed = workflow_service.check_solver_results(
            CheckSolverResultsParams(job_id=submitted.job_id)
        )
        if completed.status == "converged":
            break
        time.sleep(0.05)

    assert completed.status == "converged"
    assert completed.is_converged is True
    assert completed.cl == 0.42
    assert completed.cd == 0.012
    assert completed.cm == -0.03
