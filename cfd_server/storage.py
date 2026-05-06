from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from .config import JOBS, WORKSPACE
from .validation import normalize_naca_code


def is_in_workspace(path: Path) -> bool:
    try:
        path.resolve().relative_to(WORKSPACE)
    except ValueError:
        return False
    return True


def resolve_in_workspace(path_str: str, suffix: str | None = None) -> Path | None:
    """Best-effort lookup that never accepts files outside WORKSPACE."""
    raw = str(path_str).strip()
    p = Path(raw) if raw else Path()

    candidates: list[Path] = []
    if raw:
        if p.is_absolute():
            candidates.append(p)
        else:
            candidates.append(WORKSPACE / p)
            candidates.append((Path.cwd() / p).resolve())

    for candidate in candidates:
        resolved = candidate.resolve()
        if not is_in_workspace(resolved):
            continue
        if resolved.is_file() and (suffix is None or resolved.suffix == suffix):
            return resolved

    if raw and p.is_absolute():
        return None

    if raw and p.name:
        matches = sorted(
            (
                f
                for f in WORKSPACE.rglob(p.name)
                if f.is_file() and (suffix is None or f.suffix == suffix)
            ),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        if matches:
            return matches[0].resolve()

    if raw:
        return None

    if suffix:
        candidates = sorted(
            (f for f in WORKSPACE.rglob(f"*{suffix}") if f.is_file()),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            return candidates[0].resolve()
    return None


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def mesh_metadata_path(mesh_path: Path) -> Path:
    return mesh_path.with_suffix(".json")


def geometry_metadata(geom_path: Path) -> dict[str, Any]:
    meta_path = geom_path.parent / "geometry.json"
    if meta_path.exists():
        try:
            return read_json(meta_path)
        except (OSError, json.JSONDecodeError):
            pass

    code, _ = normalize_naca_code(geom_path.stem)
    return {
        "naca_code": code,
        "chord_length": 1.0,
        "file_path": str(geom_path),
        "n_points_per_side": None,
        "normalized": False,
    }


def mesh_metadata(mesh_path: Path) -> dict[str, Any] | None:
    meta_path = mesh_metadata_path(mesh_path)
    if meta_path.exists():
        try:
            return read_json(meta_path)
        except (OSError, json.JSONDecodeError):
            return None

    dat_files = sorted(mesh_path.parent.glob("naca*.dat"))
    if not dat_files:
        return None
    geom_meta = geometry_metadata(dat_files[0])
    return {
        "mesh_file": str(mesh_path),
        "geometry_file": str(dat_files[0]),
        "naca_code": geom_meta.get("naca_code"),
        "chord_length": geom_meta.get("chord_length", 1.0),
        "mesh_density": "unknown",
        "solver_effective": False,
    }


def json_ready_job(job: dict[str, Any]) -> dict[str, Any]:
    serializable = dict(job)
    for key in ("cp_upper", "cp_lower"):
        value = serializable.get(key)
        if isinstance(value, np.ndarray):
            serializable[key] = value.tolist()
    return serializable


def job_result_path(job_id: str) -> Path:
    return WORKSPACE / f"job_{job_id}" / "result.json"


def store_job(job_id: str, job: dict[str, Any]) -> None:
    JOBS[job_id] = job
    write_json(job_result_path(job_id), json_ready_job(job))


def load_job(job_id: str) -> dict[str, Any] | None:
    if job_id in JOBS:
        return JOBS[job_id]

    result_path = job_result_path(job_id)
    if not result_path.exists():
        return None

    try:
        job = read_json(result_path)
    except (OSError, json.JSONDecodeError):
        return None

    JOBS[job_id] = job
    return job


def latest_job_id() -> str | None:
    if JOBS:
        return next(reversed(JOBS))

    result_files = sorted(
        WORKSPACE.glob("job_*/result.json"),
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )
    if not result_files:
        return None
    return result_files[0].parent.name.removeprefix("job_")


def resolve_job(job_id: str) -> tuple[str | None, dict[str, Any] | None]:
    requested = str(job_id).strip()
    if requested:
        job = load_job(requested)
        if job is not None:
            return requested, job

    latest_id = latest_job_id()
    if latest_id is None:
        return None, None
    return latest_id, load_job(latest_id)
