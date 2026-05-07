from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import aerosandbox as asb
import numpy as np

from cfd_server.core.config import (
    DEFAULT_INCLUDE_360_DEG_EFFECTS,
    DEFAULT_MODEL_SIZE,
    DEFAULT_N_CRIT,
    DEFAULT_XTR_LOWER,
    DEFAULT_XTR_UPPER,
)

# NeuralFoil samples 32 chordwise stations on each surface, cosine-clustered
# (denser near LE/TE). We approximate with cell-center cosine spacing.
NF_N = 32
_i = np.arange(NF_N)
NF_X_STATIONS = 0.5 * (1.0 - np.cos(np.pi * (2 * _i + 1) / (2 * NF_N)))


@dataclass(frozen=True)
class NeuralFoilSettings:
    n_crit: float = DEFAULT_N_CRIT
    xtr_upper: float = DEFAULT_XTR_UPPER
    xtr_lower: float = DEFAULT_XTR_LOWER
    model_size: str = DEFAULT_MODEL_SIZE
    include_360_deg_effects: bool = DEFAULT_INCLUDE_360_DEG_EFFECTS

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_cp_distribution(nf_result: dict) -> tuple[np.ndarray, np.ndarray]:
    """Derive (Cp_upper, Cp_lower) at NF_X_STATIONS from NeuralFoil output."""
    cp_u = np.array(
        [1.0 - float(nf_result[f"upper_bl_ue/vinf_{i}"][0]) ** 2 for i in range(NF_N)]
    )
    cp_l = np.array(
        [1.0 - float(nf_result[f"lower_bl_ue/vinf_{i}"][0]) ** 2 for i in range(NF_N)]
    )
    return cp_u, cp_l


def run_neuralfoil(
    naca_code: str,
    alpha: float,
    reynolds: float,
    mach: float,
    settings: NeuralFoilSettings,
) -> dict:
    af = asb.Airfoil(name=f"naca{naca_code}")
    return af.get_aero_from_neuralfoil(
        alpha=alpha,
        Re=reynolds,
        mach=mach,
        n_crit=settings.n_crit,
        xtr_upper=settings.xtr_upper,
        xtr_lower=settings.xtr_lower,
        model_size=settings.model_size,
        include_360_deg_effects=settings.include_360_deg_effects,
    )


def compute_polar(
    naca_code: str,
    reynolds: float,
    mach: float,
    settings: NeuralFoilSettings,
    alpha_min: float = -10.0,
    alpha_max: float = 20.0,
    n_points: int = 31,
) -> dict[str, np.ndarray]:
    """Sweep alpha and collect CL, CD, CM using NeuralFoil's vectorized call."""
    alphas = np.linspace(alpha_min, alpha_max, n_points)
    af = asb.Airfoil(name=f"naca{naca_code}")
    res = af.get_aero_from_neuralfoil(
        alpha=alphas,
        Re=reynolds,
        mach=mach,
        n_crit=settings.n_crit,
        xtr_upper=settings.xtr_upper,
        xtr_lower=settings.xtr_lower,
        model_size=settings.model_size,
        include_360_deg_effects=settings.include_360_deg_effects,
    )
    return {
        "alpha": alphas,
        "CL": np.array(res["CL"]),
        "CD": np.array(res["CD"]),
        "CM": np.array(res["CM"]),
    }


def settings_from_job(job: dict[str, Any]) -> NeuralFoilSettings:
    return NeuralFoilSettings(
        n_crit=float(job.get("n_crit", DEFAULT_N_CRIT)),
        xtr_upper=float(job.get("xtr_upper", DEFAULT_XTR_UPPER)),
        xtr_lower=float(job.get("xtr_lower", DEFAULT_XTR_LOWER)),
        model_size=str(job.get("model_size", DEFAULT_MODEL_SIZE)),
        include_360_deg_effects=bool(
            job.get("include_360_deg_effects", DEFAULT_INCLUDE_360_DEG_EFFECTS)
        ),
    )


def lift_to_drag(cl: float, cd: float) -> float:
    return float("inf") if abs(cd) < 1e-12 else cl / cd
