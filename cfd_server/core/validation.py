from __future__ import annotations

import re
from typing import Any

import numpy as np

NACA_4_OR_5_RE = re.compile(r"^\d{4,5}$")


def error(message: str, **extra: Any) -> dict[str, Any]:
    return {"status": "error", "message": message, **extra}


def normalize_naca_code(naca_code: str) -> tuple[str | None, str | None]:
    code = str(naca_code).strip().lower()
    if code.startswith("naca"):
        code = code[4:]
    if "-" in code or (code.isdigit() and len(code) == 5 and code.startswith("6")):
        return (
            None,
            "NACA 6-series airfoils are not supported yet. "
            "Use a supported 4/5-digit NACA code such as '0012', '2412', or '23012'.",
        )
    if not NACA_4_OR_5_RE.fullmatch(code):
        return (
            None,
            "naca_code must be a supported NACA 4- or 5-digit code, "
            "e.g. '0012', '2412', or '23012'.",
        )
    return code, None


def finite_float(
    value: float,
    name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    min_inclusive: bool = True,
    max_inclusive: bool = True,
) -> tuple[float | None, str | None]:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None, f"{name} must be a number."
    if not np.isfinite(parsed):
        return None, f"{name} must be finite."
    if min_value is not None:
        ok = parsed >= min_value if min_inclusive else parsed > min_value
        if not ok:
            comparator = ">=" if min_inclusive else ">"
            return None, f"{name} must be {comparator} {min_value}."
    if max_value is not None:
        ok = parsed <= max_value if max_inclusive else parsed < max_value
        if not ok:
            comparator = "<=" if max_inclusive else "<"
            return None, f"{name} must be {comparator} {max_value}."
    return parsed, None


def optional_positive_float(
    value: float | None,
    name: str,
) -> tuple[float | None, str | None]:
    if value is None:
        return None, None
    return positive_float(value, name)


def positive_float(value: float, name: str) -> tuple[float | None, str | None]:
    return finite_float(value, name, min_value=0.0, min_inclusive=False)


def fraction(value: float, name: str) -> tuple[float | None, str | None]:
    return finite_float(value, name, min_value=0.0, max_value=1.0)


def positive_int(value: int, name: str) -> tuple[int | None, str | None]:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None, f"{name} must be an integer."
    if parsed <= 0:
        return None, f"{name} must be > 0."
    return parsed, None


def int_in_range(
    value: int,
    name: str,
    *,
    min_value: int,
    max_value: int | None = None,
) -> tuple[int | None, str | None]:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None, f"{name} must be an integer."
    if parsed < min_value:
        return None, f"{name} must be >= {min_value}."
    if max_value is not None and parsed > max_value:
        return None, f"{name} must be <= {max_value}."
    return parsed, None


def member(value: str, name: str, allowed: set[str]) -> tuple[str | None, str | None]:
    parsed = str(value).strip().lower()
    if parsed not in allowed:
        return None, f"{name} must be one of: {', '.join(sorted(allowed))}."
    return parsed, None
