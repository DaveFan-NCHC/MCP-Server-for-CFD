from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402

from cfd_server.mesh.gmsh import read_airfoil_dat


_SU2_ELEMENT_NODES = {
    3: 2,  # line
    5: 3,  # triangle
    9: 4,  # quadrilateral
}


def _section_size(line: str) -> int:
    value = line.split("=", 1)[1].strip().split()[0]
    return int(value)


def _parse_su2_mesh(mesh_path: Path) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    lines = mesh_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    points: np.ndarray | None = None
    cells: list[tuple[int, ...]] = []

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("NPOIN="):
            n_points = _section_size(line)
            parsed_points: list[tuple[float, float]] = []
            for raw in lines[i + 1 : i + 1 + n_points]:
                parts = raw.strip().split()
                if len(parts) < 2:
                    continue
                parsed_points.append((float(parts[0]), float(parts[1])))
            points = np.asarray(parsed_points, dtype=float)
            i += n_points + 1
            continue

        if line.startswith("NELEM="):
            n_elements = _section_size(line)
            for raw in lines[i + 1 : i + 1 + n_elements]:
                parts = raw.strip().split()
                if not parts:
                    continue
                try:
                    element_type = int(parts[0])
                except ValueError:
                    continue
                node_count = _SU2_ELEMENT_NODES.get(element_type)
                if node_count is None:
                    continue
                node_ids = tuple(int(value) for value in parts[1 : 1 + node_count])
                if len(node_ids) == node_count:
                    cells.append(node_ids)
            i += n_elements + 1
            continue

        i += 1

    if points is None or points.size == 0:
        raise ValueError(f"SU2 mesh has no point coordinates: {mesh_path}")
    if not cells:
        raise ValueError(f"SU2 mesh has no plottable 2D elements: {mesh_path}")

    max_node = len(points) - 1
    cells = [
        cell
        for cell in cells
        if all(0 <= node_id <= max_node for node_id in cell)
    ]
    if not cells:
        raise ValueError(
            f"SU2 mesh element connectivity is outside point range: {mesh_path}"
        )
    return points, cells


def _unique_edges(cells: list[tuple[int, ...]]) -> np.ndarray:
    edge_set: set[tuple[int, int]] = set()
    for cell in cells:
        if len(cell) == 2:
            edge_set.add(tuple(sorted((cell[0], cell[1]))))
            continue
        for index, start in enumerate(cell):
            end = cell[(index + 1) % len(cell)]
            edge_set.add(tuple(sorted((start, end))))
    return np.asarray(sorted(edge_set), dtype=int)


def _add_line_collection(
    ax: Any,
    x: np.ndarray,
    y: np.ndarray,
    edges: np.ndarray,
    *,
    xlim: tuple[float, float] | None = None,
    ylim: tuple[float, float] | None = None,
    linewidth: float = 0.25,
    alpha: float = 0.35,
) -> None:
    if edges.size == 0:
        return

    selected_edges = edges
    if xlim is not None and ylim is not None:
        edge_x = x[edges]
        edge_y = y[edges]
        inside = (
            (np.max(edge_x, axis=1) >= xlim[0])
            & (np.min(edge_x, axis=1) <= xlim[1])
            & (np.max(edge_y, axis=1) >= ylim[0])
            & (np.min(edge_y, axis=1) <= ylim[1])
        )
        selected_edges = edges[inside]
        if selected_edges.size == 0:
            return

    segments = np.stack(
        [
            np.column_stack((x[selected_edges[:, 0]], y[selected_edges[:, 0]])),
            np.column_stack((x[selected_edges[:, 1]], y[selected_edges[:, 1]])),
        ],
        axis=1,
    )
    ax.add_collection(
        LineCollection(
            segments,
            colors="#263238",
            linewidths=linewidth,
            alpha=alpha,
        )
    )


def _finish_mesh_axis(
    ax: Any,
    *,
    title: str,
    xlim: tuple[float, float],
    ylim: tuple[float, float],
) -> None:
    ax.set_title(title)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.set_xlabel("x/c")
    ax.set_ylabel("y/c")
    ax.grid(True, alpha=0.18, linewidth=0.5)


def _plot_su2_mesh(
    axes: np.ndarray,
    *,
    mesh_path: Path,
    chord_length: float,
) -> int:
    points, cells = _parse_su2_mesh(mesh_path)
    edges = _unique_edges(cells)
    x = points[:, 0] / chord_length
    y = points[:, 1] / chord_length

    x_pad = max((float(np.max(x)) - float(np.min(x))) * 0.04, 0.2)
    y_pad = max((float(np.max(y)) - float(np.min(y))) * 0.04, 0.2)
    overview_xlim = (float(np.min(x)) - x_pad, float(np.max(x)) + x_pad)
    overview_ylim = (float(np.min(y)) - y_pad, float(np.max(y)) + y_pad)
    near_xlim = (-0.25, 1.35)
    near_ylim = (-0.45, 0.45)

    _add_line_collection(
        axes[0],
        x,
        y,
        edges,
        linewidth=0.18,
        alpha=0.28,
    )
    _finish_mesh_axis(
        axes[0],
        title="Mesh overview",
        xlim=overview_xlim,
        ylim=overview_ylim,
    )

    _add_line_collection(
        axes[1],
        x,
        y,
        edges,
        xlim=near_xlim,
        ylim=near_ylim,
        linewidth=0.35,
        alpha=0.55,
    )
    _finish_mesh_axis(
        axes[1],
        title="Airfoil near-field mesh",
        xlim=near_xlim,
        ylim=near_ylim,
    )
    return len(cells)


def _placeholder_segments(
    coords: np.ndarray,
    *,
    domain_size: float,
) -> list[np.ndarray]:
    center = np.array([0.5, 0.0], dtype=float)
    theta = np.linspace(0.0, 2.0 * np.pi, 241)
    segments: list[np.ndarray] = []

    for radius in np.geomspace(0.18, max(domain_size, 1.0), 9):
        ellipse = np.column_stack(
            (
                center[0] + radius * np.cos(theta),
                center[1] + 0.7 * radius * np.sin(theta),
            )
        )
        segments.append(ellipse)

    radial_angles = np.linspace(0.0, 2.0 * np.pi, 33, endpoint=False)
    for angle in radial_angles:
        start = center + np.array([0.18 * np.cos(angle), 0.12 * np.sin(angle)])
        end = center + np.array(
            [domain_size * np.cos(angle), 0.7 * domain_size * np.sin(angle)]
        )
        segments.append(np.vstack((start, end)))

    closed_airfoil = np.vstack((coords, coords[0]))
    segments.append(closed_airfoil)
    return segments


def _plot_placeholder_mesh(
    axes: np.ndarray,
    *,
    geometry_file: Path,
    chord_length: float,
    domain_size: float,
) -> int:
    coords = read_airfoil_dat(geometry_file) / chord_length
    segments = _placeholder_segments(coords, domain_size=domain_size)
    overview_xlim = (0.5 - domain_size * 1.05, 0.5 + domain_size * 1.05)
    overview_ylim = (-domain_size * 0.78, domain_size * 0.78)
    near_xlim = (-0.25, 1.35)
    near_ylim = (-0.45, 0.45)

    for ax, xlim, ylim, linewidth, alpha in (
        (axes[0], overview_xlim, overview_ylim, 0.35, 0.35),
        (axes[1], near_xlim, near_ylim, 0.55, 0.55),
    ):
        ax.add_collection(
            LineCollection(
                segments,
                colors="#263238",
                linewidths=linewidth,
                alpha=alpha,
            )
        )
        ax.fill(coords[:, 0], coords[:, 1], color="white", zorder=3)
        ax.plot(coords[:, 0], coords[:, 1], color="black", linewidth=1.1, zorder=4)

    _finish_mesh_axis(
        axes[0],
        title="Placeholder mesh preview",
        xlim=overview_xlim,
        ylim=overview_ylim,
    )
    _finish_mesh_axis(
        axes[1],
        title="Airfoil near-field preview",
        xlim=near_xlim,
        ylim=near_ylim,
    )
    return len(segments)


def render_mesh_preview(
    *,
    mesh_file: Path,
    geometry_file: Path,
    output_file: Path,
    naca_code: str,
    chord_length: float,
    domain_size: float,
    mesh_density: str,
    mesh_format: str,
) -> Path:
    """Render a PNG preview for a generated airfoil mesh."""
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), constrained_layout=True)
    try:
        if mesh_format == "su2":
            item_count = _plot_su2_mesh(
                axes,
                mesh_path=mesh_file,
                chord_length=chord_length,
            )
            count_label = f"{item_count:,} elements"
        else:
            item_count = _plot_placeholder_mesh(
                axes,
                geometry_file=geometry_file,
                chord_length=chord_length,
                domain_size=domain_size,
            )
            count_label = f"{item_count:,} preview curves"

        fig.suptitle(
            (
                f"NACA{naca_code} {mesh_format} mesh | "
                f"density={mesh_density} | {count_label}"
            ),
            fontsize=11,
        )
        output_file.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(output_file, format="png", dpi=140, bbox_inches="tight")
        return output_file
    finally:
        plt.close(fig)
