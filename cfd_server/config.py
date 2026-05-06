from __future__ import annotations

from pathlib import Path
from typing import Any

WORKSPACE = (Path(__file__).resolve().parent.parent / "jobs").resolve()
WORKSPACE.mkdir(parents=True, exist_ok=True)

JOBS: dict[str, dict[str, Any]] = {}

MESH_CELL_COUNTS = {"coarse": 8000, "medium": 25000, "fine": 80000}
AIR_KINEMATIC_VISCOSITY = 1.5e-5
SPEED_OF_SOUND = 343.0
MAX_SURROGATE_MACH = 0.8
DEFAULT_N_CRIT = 9.0
DEFAULT_XTR_UPPER = 1.0
DEFAULT_XTR_LOWER = 1.0
DEFAULT_MODEL_SIZE = "large"
DEFAULT_INCLUDE_360_DEG_EFFECTS = True

MODEL_SIZES = {"xxsmall", "xsmall", "small", "medium", "large", "xlarge"}
SOLVER_BACKENDS = {"neuralfoil", "su2"}
SU2_SOLVER_EXECUTABLE = "SU2_CFD"
GMSH_EXECUTABLE = "gmsh"
MESH_FORMATS = {"placeholder", "su2"}
