from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import matplotlib.tri as mtri
import numpy as np

from .config import WORKSPACE


@dataclass(frozen=True)
class VtuData:
    points: np.ndarray
    point_data: dict[str, np.ndarray]
    connectivity: np.ndarray | None = None
    offsets: np.ndarray | None = None
    cell_types: np.ndarray | None = None


_VTK_DTYPES = {
    "Float32": "f4",
    "Float64": "f8",
    "Int32": "i4",
    "UInt32": "u4",
    "Int64": "i8",
    "UInt64": "u8",
    "UInt8": "u1",
}


def _byte_order(root: ET.Element) -> str:
    value = root.attrib.get("byte_order", "LittleEndian")
    if value == "LittleEndian":
        return "<"
    if value == "BigEndian":
        return ">"
    raise ValueError(f"Unsupported VTK byte_order: {value}")


def _header_dtype(root: ET.Element, endian: str) -> np.dtype:
    header_type = root.attrib.get("header_type", "UInt32")
    dtype_name = _VTK_DTYPES.get(header_type)
    if dtype_name is None:
        raise ValueError(f"Unsupported VTK header_type: {header_type}")
    return np.dtype(endian + dtype_name)


def _array_dtype(array: ET.Element, endian: str) -> np.dtype:
    vtk_type = array.attrib.get("type")
    dtype_name = _VTK_DTYPES.get(str(vtk_type))
    if dtype_name is None:
        raise ValueError(f"Unsupported VTK DataArray type: {vtk_type}")
    return np.dtype(endian + dtype_name)


def _appended_payload(data: bytes, header_start: int) -> tuple[bytes, ET.Element]:
    appended_index = data.index(b"<AppendedData", header_start)
    underscore_index = data.index(b"_", appended_index)
    xml_text = data[:appended_index].decode("utf-8", errors="ignore") + "</VTKFile>"
    return data[underscore_index + 1 :], ET.fromstring(xml_text)


def _read_appended_array(
    payload: bytes,
    array: ET.Element,
    *,
    endian: str,
    header_dtype: np.dtype,
) -> np.ndarray:
    if array.attrib.get("format") != "appended":
        raise ValueError("Only appended VTK DataArray format is supported.")

    offset = int(array.attrib["offset"])
    header_size = header_dtype.itemsize
    block_len = int(np.frombuffer(payload, dtype=header_dtype, count=1, offset=offset)[0])
    start = offset + header_size
    end = start + block_len
    dtype = _array_dtype(array, endian)
    values = np.frombuffer(payload[start:end], dtype=dtype).copy()

    components = int(array.attrib.get("NumberOfComponents", "1"))
    if components > 1:
        values = values.reshape((-1, components))
    return values


def read_vtu(path: Path) -> VtuData:
    data = path.read_bytes()
    payload, root = _appended_payload(data, 0)
    endian = _byte_order(root)
    header_dtype = _header_dtype(root, endian)

    piece = root.find("./UnstructuredGrid/Piece")
    if piece is None:
        raise ValueError(f"VTU file has no UnstructuredGrid/Piece: {path}")

    points_array = piece.find("./Points/DataArray")
    if points_array is None:
        raise ValueError(f"VTU file has no point coordinates: {path}")
    points = _read_appended_array(
        payload,
        points_array,
        endian=endian,
        header_dtype=header_dtype,
    )

    cell_arrays = {
        array.attrib.get("Name", ""): array for array in piece.findall("./Cells/DataArray")
    }
    connectivity = None
    offsets = None
    cell_types = None
    if "connectivity" in cell_arrays and "offsets" in cell_arrays and "types" in cell_arrays:
        connectivity = _read_appended_array(
            payload,
            cell_arrays["connectivity"],
            endian=endian,
            header_dtype=header_dtype,
        )
        offsets = _read_appended_array(
            payload,
            cell_arrays["offsets"],
            endian=endian,
            header_dtype=header_dtype,
        )
        cell_types = _read_appended_array(
            payload,
            cell_arrays["types"],
            endian=endian,
            header_dtype=header_dtype,
        )

    point_data: dict[str, np.ndarray] = {}
    for array in piece.findall("./PointData/DataArray"):
        name = array.attrib.get("Name", "").strip()
        if not name:
            continue
        point_data[name] = _read_appended_array(
            payload,
            array,
            endian=endian,
            header_dtype=header_dtype,
        )

    return VtuData(
        points=np.asarray(points, dtype=float),
        point_data=point_data,
        connectivity=connectivity,
        offsets=offsets,
        cell_types=cell_types,
    )


def latest_su2_output(work_dir: Path, basename: str) -> Path | None:
    candidates = sorted(
        work_dir.glob(f"{basename}*.vtu"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def _resolve_workspace_path(path_value: Any) -> Path:
    path = Path(str(path_value or ""))
    if path.is_file() or path.is_dir():
        return path
    parts = path.parts
    if "jobs" in parts:
        job_relative = Path(*parts[parts.index("jobs") + 1 :])
        candidate = WORKSPACE / job_relative
        if candidate.exists():
            return candidate
    if path.name:
        matches = sorted(
            WORKSPACE.rglob(path.name),
            key=lambda candidate: candidate.stat().st_mtime,
            reverse=True,
        )
        if matches:
            return matches[0]
    return path


def surface_cp_data(job: dict[str, Any]) -> dict[str, np.ndarray]:
    work_dir = _resolve_workspace_path(job["work_dir"])
    surface_path = _resolve_workspace_path(job.get("su2_surface_file"))
    if not surface_path.is_file():
        surface_path = latest_su2_output(work_dir, "surface_flow") or Path()
    if not surface_path.is_file():
        raise FileNotFoundError(f"SU2 surface output not found in {work_dir}")

    data = read_vtu(surface_path)
    cp = data.point_data.get("Pressure_Coefficient")
    if cp is None:
        raise ValueError(f"Pressure_Coefficient not found in {surface_path}")

    chord = float(job.get("chord_length", 1.0))
    x = data.points[:, 0] / chord
    y = data.points[:, 1] / chord
    cp = np.asarray(cp, dtype=float).reshape(-1)

    upper_mask = y >= 0.0
    lower_mask = ~upper_mask
    if np.count_nonzero(upper_mask) < 3 or np.count_nonzero(lower_mask) < 3:
        median_y = float(np.median(y))
        upper_mask = y >= median_y
        lower_mask = ~upper_mask

    upper_order = np.argsort(x[upper_mask])
    lower_order = np.argsort(x[lower_mask])
    return {
        "x": x,
        "y": y,
        "cp": cp,
        "upper_x": x[upper_mask][upper_order],
        "upper_cp": cp[upper_mask][upper_order],
        "lower_x": x[lower_mask][lower_order],
        "lower_cp": cp[lower_mask][lower_order],
        "surface_file": np.array([str(surface_path)]),
    }


def _triangles_from_vtu(data: VtuData) -> np.ndarray:
    if data.connectivity is None or data.offsets is None or data.cell_types is None:
        raise ValueError("VTU file does not contain cell connectivity.")

    triangles: list[tuple[int, int, int]] = []
    start = 0
    for offset, cell_type in zip(data.offsets.astype(int), data.cell_types.astype(int)):
        cell = data.connectivity[start:offset].astype(int)
        start = int(offset)
        if cell_type == 5 and len(cell) == 3:
            triangles.append((int(cell[0]), int(cell[1]), int(cell[2])))
        elif cell_type == 9 and len(cell) == 4:
            triangles.append((int(cell[0]), int(cell[1]), int(cell[2])))
            triangles.append((int(cell[0]), int(cell[2]), int(cell[3])))
    if not triangles:
        raise ValueError("VTU file has no triangle or quad cells to contour.")
    return np.asarray(triangles, dtype=int)


def volume_field_data(job: dict[str, Any], field_name: str) -> dict[str, Any]:
    work_dir = _resolve_workspace_path(job["work_dir"])
    volume_path = _resolve_workspace_path(job.get("su2_volume_file"))
    if not volume_path.is_file():
        volume_path = latest_su2_output(work_dir, "flow") or Path()
    if not volume_path.is_file():
        raise FileNotFoundError(f"SU2 volume output not found in {work_dir}")

    data = read_vtu(volume_path)
    values = data.point_data.get(field_name)
    if values is None:
        available = ", ".join(sorted(data.point_data))
        raise ValueError(f"{field_name} not found in {volume_path}. Available: {available}")

    chord = float(job.get("chord_length", 1.0))
    x = data.points[:, 0] / chord
    y = data.points[:, 1] / chord
    values = np.asarray(values, dtype=float).reshape(-1)
    triangles = _triangles_from_vtu(data)
    return {
        "x": x,
        "y": y,
        "values": values,
        "triangles": triangles,
        "volume_file": str(volume_path),
        "field_name": field_name,
    }


def make_triangulation(
    field: dict[str, Any],
    *,
    xlim: tuple[float, float],
    ylim: tuple[float, float],
) -> mtri.Triangulation:
    x = np.asarray(field["x"], dtype=float)
    y = np.asarray(field["y"], dtype=float)
    triangles = np.asarray(field["triangles"], dtype=int)
    triangulation = mtri.Triangulation(x, y, triangles)

    cx = np.mean(x[triangles], axis=1)
    cy = np.mean(y[triangles], axis=1)
    mask = (cx < xlim[0]) | (cx > xlim[1]) | (cy < ylim[0]) | (cy > ylim[1])
    triangulation.set_mask(mask)
    return triangulation
