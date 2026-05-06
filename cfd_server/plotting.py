from __future__ import annotations

import io
from typing import Any

import aerosandbox as asb
import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from .neuralfoil import (
    NF_X_STATIONS,
    compute_polar,
    lift_to_drag,
    settings_from_job,
)


def _plot_airfoil(ax, naca_code: str, aoa_deg: float = 0.0) -> None:
    af = asb.Airfoil(name=f"naca{naca_code}")
    coords = af.coordinates.copy()
    if aoa_deg != 0.0:
        a = np.deg2rad(-aoa_deg)
        rotation = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
        coords = coords @ rotation.T
    ax.fill(coords[:, 0], coords[:, 1], color="#444", alpha=0.85)
    ax.plot(coords[:, 0], coords[:, 1], color="black", linewidth=1.0)
    ax.set_aspect("equal")
    ax.set_xlim(-0.2, 1.2)
    ax.set_ylim(-0.4, 0.4)
    ax.grid(True, alpha=0.3)
    ax.set_xlabel("x/c")
    ax.set_ylabel("y/c")


def _plot_cp(ax, job: dict[str, Any]) -> None:
    cp_upper = np.asarray(job["cp_upper"], dtype=float)
    cp_lower = np.asarray(job["cp_lower"], dtype=float)
    ax.plot(NF_X_STATIONS, cp_upper, "-o", ms=3, color="#1f77b4", label="Upper")
    ax.plot(NF_X_STATIONS, cp_lower, "-s", ms=3, color="#d62728", label="Lower")
    ax.axhline(0.0, color="grey", lw=0.5, ls="--")
    ax.invert_yaxis()
    ax.set_xlabel("x/c")
    ax.set_ylabel("Cp")
    ax.set_title(f"Pressure distribution (alpha={job['aoa']} deg)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best", fontsize=9)


def _plot_polar_cl_cd_alpha(
    ax,
    polar: dict[str, np.ndarray],
    current_aoa: float,
    current_cl: float,
) -> None:
    ax2 = ax.twinx()
    ax.plot(polar["alpha"], polar["CL"], "-o", ms=3, color="#1f77b4", label="CL")
    ax2.plot(polar["alpha"], polar["CD"], "-s", ms=3, color="#d62728", label="CD")
    ax.axvline(current_aoa, color="black", lw=0.5, ls=":", alpha=0.6)
    ax.scatter(
        [current_aoa],
        [current_cl],
        color="#1f77b4",
        s=60,
        zorder=5,
        edgecolor="black",
        linewidth=1.0,
    )
    ax.set_xlabel("alpha (deg)")
    ax.set_ylabel("CL", color="#1f77b4")
    ax2.set_ylabel("CD", color="#d62728")
    ax.tick_params(axis="y", labelcolor="#1f77b4")
    ax2.tick_params(axis="y", labelcolor="#d62728")
    ax.grid(True, alpha=0.3)
    ax.set_title("Lift & Drag polar")


def _plot_drag_polar(
    ax,
    polar: dict[str, np.ndarray],
    current_cd: float,
    current_cl: float,
) -> None:
    ax.plot(polar["CD"], polar["CL"], "-o", ms=3, color="#2ca02c")
    ax.scatter(
        [current_cd],
        [current_cl],
        color="black",
        s=60,
        zorder=5,
        edgecolor="white",
        linewidth=1.5,
        label="current alpha",
    )
    ax.set_xlabel("CD")
    ax.set_ylabel("CL")
    ax.set_title("Drag polar (CL vs CD)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best", fontsize=9)


def render_visualization(
    job_id: str,
    job: dict[str, Any],
    plot_kind: str,
    *,
    alpha_min: float = -10.0,
    alpha_max: float = 20.0,
    alpha_points: int = 31,
) -> tuple[str, bytes]:
    title_main = (
        f"NACA{job['naca_code']} | alpha={job['aoa']} deg | "
        f"V={job['velocity']} m/s | Re={job['reynolds']:.2e} | M={job['mach']:.3f}"
    )
    ld = lift_to_drag(float(job["cl"]), float(job["cd"]))
    title_results = (
        f"CL={job['cl']:.4f}  CD={job['cd']:.4f}  CM={job['cm']:.4f}  "
        f"L/D={ld:.1f}"
    )

    solver_backend = job.get("solver_backend", "neuralfoil")
    settings = settings_from_job(job)
    polar = None

    if plot_kind == "summary":
        fig, ax = plt.subplots(figsize=(8, 4))
        _plot_airfoil(ax, job["naca_code"], aoa_deg=job["aoa"])
        ax.set_title(f"{title_main}\n{title_results}")

    elif plot_kind == "cp":
        fig, ax = plt.subplots(figsize=(8, 5))
        _plot_cp(ax, job)
        fig.suptitle(f"{title_main}\n{title_results}", fontsize=10)

    elif plot_kind == "polar":
        polar = compute_polar(
            job["naca_code"],
            job["reynolds"],
            job["mach"],
            settings,
            alpha_min=alpha_min,
            alpha_max=alpha_max,
            n_points=alpha_points,
        )
        fig, ax = plt.subplots(figsize=(8, 5))
        _plot_polar_cl_cd_alpha(ax, polar, job["aoa"], job["cl"])
        fig.suptitle(f"{title_main}\n{title_results}", fontsize=10)

    elif plot_kind == "drag_polar":
        polar = compute_polar(
            job["naca_code"],
            job["reynolds"],
            job["mach"],
            settings,
            alpha_min=alpha_min,
            alpha_max=alpha_max,
            n_points=alpha_points,
        )
        fig, ax = plt.subplots(figsize=(7, 6))
        _plot_drag_polar(ax, polar, job["cd"], job["cl"])
        fig.suptitle(f"{title_main}\n{title_results}", fontsize=10)

    else:
        polar = compute_polar(
            job["naca_code"],
            job["reynolds"],
            job["mach"],
            settings,
            alpha_min=alpha_min,
            alpha_max=alpha_max,
            n_points=alpha_points,
        )
        fig, axes = plt.subplots(2, 2, figsize=(13, 9))
        _plot_airfoil(axes[0, 0], job["naca_code"], aoa_deg=job["aoa"])
        axes[0, 0].set_title(f"NACA{job['naca_code']} @ alpha={job['aoa']} deg")
        _plot_cp(axes[0, 1], job)
        _plot_polar_cl_cd_alpha(axes[1, 0], polar, job["aoa"], job["cl"])
        _plot_drag_polar(axes[1, 1], polar, job["cd"], job["cl"])
        fig.suptitle(f"{title_main}\n{title_results}", fontsize=11, y=1.00)
        fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    plt.close(fig)

    summary_lines = [
        f"Successfully generated '{plot_kind}' plot for job {job_id} (NACA{job['naca_code']}).",
        f"Conditions: alpha={job['aoa']} deg, V={job['velocity']} m/s, Re={job['reynolds']:.2e}, M={job['mach']:.3f}",
        f"Results at this alpha: CL={job['cl']:.4f}, CD={job['cd']:.4f}, CM={job['cm']:.4f}, L/D={ld:.1f}",
    ]
    if solver_backend == "su2":
        summary_lines.insert(
            2,
            "SU2 settings: "
            f"turbulence_model={job.get('turbulence_model')}, "
            f"cfl_number={job.get('cfl_number')}, "
            f"convergence_residual={job.get('convergence_residual')}",
        )
    else:
        summary_lines.insert(
            2,
            "NeuralFoil settings: "
            f"n_crit={settings.n_crit}, "
            f"xtr_upper={settings.xtr_upper}, "
            f"xtr_lower={settings.xtr_lower}, "
            f"model_size={settings.model_size}, "
            f"include_360_deg_effects={settings.include_360_deg_effects}",
        )
    if plot_kind == "cp":
        cp_upper = np.asarray(job["cp_upper"], dtype=float)
        cp_lower = np.asarray(job["cp_lower"], dtype=float)
        summary_lines.append(
            f"Cp distribution: upper-surface peak suction Cp_min~{float(np.min(cp_upper)):.3f} "
            f"near x/c={float(NF_X_STATIONS[int(np.argmin(cp_upper))]):.3f}; "
            f"lower-surface stagnation peak Cp_max~{float(np.max(cp_lower)):.3f}."
        )
    if polar is not None:
        i_clmax = int(np.argmax(polar["CL"]))
        polar_ld = np.divide(
            polar["CL"],
            polar["CD"],
            out=np.full_like(polar["CL"], np.inf, dtype=float),
            where=np.abs(polar["CD"]) >= 1e-12,
        )
        i_ldmax = int(np.argmax(polar_ld))
        summary_lines.append(
            f"Polar sweep alpha=[{polar['alpha'][0]:.1f}, {polar['alpha'][-1]:.1f}] deg: "
            f"CL_max={polar['CL'][i_clmax]:.3f} at alpha={polar['alpha'][i_clmax]:.1f} deg; "
            f"max L/D={polar_ld[i_ldmax]:.1f} at alpha={polar['alpha'][i_ldmax]:.1f} deg."
        )
        if polar["alpha"][i_clmax] >= polar["alpha"][-1] - 1e-6:
            summary_lines.append(
                "Note: CL_max is at the upper edge of the sweep; true stall may be beyond this alpha range."
            )
        else:
            summary_lines.append(
                "Note: NeuralFoil accuracy degrades past alpha~15 deg; stall point is approximate."
            )

    return "\n".join(summary_lines), buf.getvalue()
