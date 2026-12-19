"""Parameter schema shim for simulation parameters.

This module is the **single source of truth** for resolving the primary-particle
diameter (in nanometres) from a stored simulation's ``parameters`` JSON blob,
regardless of whether it was persisted under the legacy v1 schema or the
current v2 schema.

Why this exists
---------------
- The Rust engine computes Radius of Gyration (Rg) as a **dimensionless**
  scalar. Every read boundary (CSV export, UI display) must multiply that value
  by ``primary_particle_diameter_nm / 2`` to obtain the nm-scaled Rg.
- Legacy simulations (v1) persisted ``primary_particle_radius_nm`` and had no
  explicit schema version. New simulations (v2) persist
  ``primary_particle_diameter_nm`` and stamp ``parameters_schema_version="v2"``.
- Downstream callers MUST NOT branch on schema version themselves: they call
  :func:`get_scale_factor_nm` / :func:`get_primary_particle_diameter_nm` and
  stay schema-agnostic.

Fallback order for :func:`get_primary_particle_diameter_nm`
-----------------------------------------------------------
1. ``params["primary_particle_diameter_nm"]`` — v2 key, used when the value is
   a positive finite number.
2. ``params["primary_particle_radius_nm"] * 2`` — v1 key, used when v2 is
   missing / zero / NaN / Inf and the radius is a positive finite number.
3. :data:`DEFAULT_DIAMETER_NM` — preserves the historical default for ancient
   rows that carry neither key.

Resolution order for :func:`get_scale_factor_nm`
------------------------------------------------
1. ``params["scale_nm"]`` — explicit factor, used when the value is a
   positive finite number (e.g. ``1.0`` stamped on imports whose geometry is
   already in nm; issue #197).
2. ``get_primary_particle_diameter_nm(params) / 2`` — the historical
   diameter-derived factor.

Non-dict input (``None``, lists, etc.), missing keys, non-numeric values,
``NaN``, ``Infinity``, zero, and negatives all fall through to the next step.

Parity
------
The TypeScript shim at ``frontend/src/lib/units.ts`` mirrors this module
byte-for-byte in fallback order and default values. If you change the rules
here, update the TS shim in the same commit or CSV and UI values will diverge.
"""

from __future__ import annotations

import math
from typing import Any

# --- Public constants --------------------------------------------------------

PARAM_KEY_DIAMETER: str = "primary_particle_diameter_nm"
"""v2 parameters key — primary particle diameter in nm."""

PARAM_KEY_RADIUS_LEGACY: str = "primary_particle_radius_nm"
"""v1 (legacy) parameters key — primary particle radius in nm."""

PARAM_KEY_SCHEMA_VERSION: str = "parameters_schema_version"
"""Parameters key that stamps the schema version (``"v2"`` for new writes)."""

PARAM_KEY_SCALE_NM: str = "scale_nm"
"""Optional explicit engine→nm scale factor (issue #197).

When present as a positive finite number it IS the factor — before any
diameter key is consulted. The import pipeline stamps ``1.0`` on geometry
that is already in nm; ``get_primary_particle_diameter_nm`` keeps resolving
the physical diameter independently of this key.
"""

DEFAULT_DIAMETER_NM: float = 50.0
"""Historical default diameter in nm (preserves the legacy radius=25 behaviour)."""

SCHEMA_VERSION_CURRENT: str = "v2"
"""Schema version stamped on all new writes."""


# --- Internal helpers --------------------------------------------------------


def _coerce_positive_finite(value: Any) -> float | None:
    """Return ``value`` as a positive finite float, or ``None`` otherwise.

    Rejects ``None``, non-numeric, booleans disguised as ints (we accept ints
    but not ``bool`` to avoid ``True``->1.0 surprises), ``NaN``, ``Infinity``,
    zero, and negatives.
    """
    # Reject bool explicitly: ``isinstance(True, int)`` is True in Python.
    if isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)):
        return None
    f = float(value)
    if not math.isfinite(f):
        return None
    if f <= 0.0:
        return None
    return f


def _coerce_nonneg_finite(value: Any) -> float | None:
    """Return ``value`` as a non-negative finite float, or ``None``.

    Same refusal set as `_coerce_positive_finite` (bool, NaN, Infinity,
    non-numeric) but 0 is allowed — the monodisperse edge of a Normal
    std is a valid degenerate distribution (#460).
    """
    if isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)):
        return None
    f = float(value)
    if not math.isfinite(f):
        return None
    if f < 0.0:
        return None
    return f


def _as_params_dict(params: Any) -> dict[str, Any] | None:
    """Return ``params`` if it's a mapping, else ``None``."""
    if isinstance(params, dict):
        return params
    return None


# --- Public API --------------------------------------------------------------


def get_primary_particle_diameter_nm(params: dict[str, Any] | None) -> float:
    """Resolve primary particle diameter in nm from v2 or v1 schema.

    Fallback order:

    1. ``params[PARAM_KEY_DIAMETER]`` if it is a positive finite number (v2).
    2. ``params[PARAM_KEY_RADIUS_LEGACY] * 2`` if the radius is a positive
       finite number (v1).
    3. :data:`DEFAULT_DIAMETER_NM` (50.0).

    Args:
        params: The simulation's stored ``parameters`` JSON blob. ``None`` or
            any non-dict input is treated as "no params available" and falls
            through to the default.

    Returns:
        The diameter in nm as a float, always positive and finite.
    """
    p = _as_params_dict(params)
    if p is None:
        return DEFAULT_DIAMETER_NM

    # Step 1: v2 key.
    dpo = _coerce_positive_finite(p.get(PARAM_KEY_DIAMETER))
    if dpo is not None:
        return dpo

    # Step 2: v1 legacy radius × 2.
    radius = _coerce_positive_finite(p.get(PARAM_KEY_RADIUS_LEGACY))
    if radius is not None:
        return radius * 2.0

    # Step 3: historical default.
    return DEFAULT_DIAMETER_NM


def get_scale_factor_nm(params: dict[str, Any] | None) -> float:
    """Return the nm-scale factor for Rg display/export.

    This is the single source of truth for the scale applied at every read
    boundary (CSV export, UI cells, chart axes). Multiply the dimensionless
    engine Rg by this value to obtain Rg in nm.

    Resolution order (issue #197 — ``scale_nm`` is an input field read in
    exactly this position by the TypeScript twin, not an import special
    case):

    1. ``params[PARAM_KEY_SCALE_NM]`` if it is a positive finite number.
    2. ``get_primary_particle_diameter_nm(params) / 2``.
    """
    p = _as_params_dict(params)
    if p is not None:
        scale = _coerce_positive_finite(p.get(PARAM_KEY_SCALE_NM))
        if scale is not None:
            return scale
    return get_primary_particle_diameter_nm(params) / 2.0


def get_schema_version(params: dict[str, Any] | None) -> str | None:
    """Detect the parameters schema version.

    Resolution rules:

    - Explicit ``params[PARAM_KEY_SCHEMA_VERSION] == "v2"`` → ``"v2"``.
    - Explicit ``params[PARAM_KEY_SCHEMA_VERSION] == "v1"`` → ``"v1"``.
    - Otherwise, infer from keys:
        * ``PARAM_KEY_DIAMETER`` present → ``"v2"``.
        * ``PARAM_KEY_DIAMETER`` absent and ``PARAM_KEY_RADIUS_LEGACY`` present
          → ``"v1"``.
        * Neither key present and no explicit version → ``None`` (ambiguous).

    Args:
        params: The simulation's stored ``parameters`` JSON blob. ``None`` or
            any non-dict input returns ``None``.

    Returns:
        ``"v2"``, ``"v1"``, or ``None`` when the schema cannot be determined.
    """
    p = _as_params_dict(params)
    if p is None:
        return None

    explicit = p.get(PARAM_KEY_SCHEMA_VERSION)
    if explicit == "v2":
        return "v2"
    if explicit == "v1":
        return "v1"

    # Inference from key presence.
    if PARAM_KEY_DIAMETER in p:
        return "v2"
    if PARAM_KEY_RADIUS_LEGACY in p:
        return "v1"

    return None


__all__ = [
    "PARAM_KEY_DIAMETER",
    "PRIMARY_SIZE_ALGORITHMS",
    "PARAM_KEY_RADIUS_LEGACY",
    "PARAM_KEY_SCHEMA_VERSION",
    "PARAM_KEY_SCALE_NM",
    "DEFAULT_DIAMETER_NM",
    "SCHEMA_VERSION_CURRENT",
    "get_primary_particle_diameter_nm",
    "get_scale_factor_nm",
    "get_schema_version",
    "primary_size_center_nm",
    "primary_size_nm_to_engine",
]


# --- #460: primary size distribution (nm ↔ engine) --------------------------


#: The algorithms that sample each primary's size (#460 S5). primary_size
#: is only valid for these; the serializer refuses it elsewhere and the
#: worker never passes it to the engine otherwise.
PRIMARY_SIZE_ALGORITHMS = frozenset(
    {"dla", "cca", "ballistic", "ballistic_cc", "tunable", "tunable_cc", "gcca"}
)



def primary_size_center_nm(primary_size: object) -> float | None:
    """The center of a primary-size distribution in nm — the conversion
    reference (D1: the engine is dimensionless; nm lives at the boundary).

    ``normal`` → mean; ``uniform`` → midpoint; ``fixed`` → value.
    ``None``/``{}``/anything else → ``None`` (the legacy path has no
    distribution to convert).
    """
    if not isinstance(primary_size, dict):
        return None
    mode = primary_size.get("mode")
    if mode == "normal":
        center = _coerce_positive_finite(primary_size.get("mean"))
    elif mode == "uniform":
        lo = _coerce_positive_finite(primary_size.get("min"))
        hi = _coerce_positive_finite(primary_size.get("max"))
        center = (lo + hi) / 2.0 if lo is not None and hi is not None else None
    elif mode == "fixed":
        center = _coerce_positive_finite(primary_size.get("value"))
    else:
        return None
    return center


def primary_size_nm_to_engine(primary_size: object) -> dict[str, float | str] | None:
    """Convert a primary-size distribution in nm to ENGINE units (#460 D1).

    Relative to the distribution's center (D1): μ→1.0, σ→σ/μ, and
    uniform/fixed endpoints become ratios. Radii sampled by the engine
    multiply by ``center_nm`` to come back to nm.

    Raises:
        ValueError: mode not fixed/normal/uniform, non-positive center,
            or a non-empty uniform range — refused at the boundary, not
            left for the engine to panic on (#292 class).
    """
    # JD460-A-005/B-004: `None` is the legacy path (no distribution), but
    # anything else that is not a non-empty dict is an INVALID shape —
    # silently running the legacy radii on a key the user did send would
    # answer 201 to a payload the contract refuses. A readable 400 here.
    if primary_size is None:
        return None
    if not isinstance(primary_size, dict) or not primary_size:
        raise ValueError(
            f"primary_size: must be a non-empty object with a 'mode', "
            f"got {primary_size!r}"
        )
    center = primary_size_center_nm(primary_size)
    if center is None or center <= 0.0:
        if isinstance(primary_size, dict) and primary_size.get("mode") in (
            "fixed",
            "normal",
            "uniform",
        ):
            raise ValueError(
                "primary_size: conversion reference must be positive, got "
                f"center {center!r} from {primary_size!r}"
            )
        raise ValueError(
            f"primary_size: mode must be fixed/normal/uniform, got "
            f"{primary_size.get('mode')!r}"
        )
    mode = primary_size["mode"]
    if mode == "fixed":
        value = _coerce_positive_finite(primary_size.get("value"))
        if value is None:
            raise ValueError("primary_size: fixed mode requires a positive 'value'")
        return {"mode": "fixed", "value": value / center}
    if mode == "normal":
        mean = _coerce_positive_finite(primary_size.get("mean"))
        # std may legitimately be 0 (the monodisperse edge), so the strict
        # positive helper does not fit; but bool and NaN still must not pass:
        # `isinstance(True, int)` is True and `NaN < 0` is False (#460
        # pre-review finding 2 — refused at the boundary, not by the engine
        # at worker time).
        std = _coerce_nonneg_finite(primary_size.get("std"))
        if mean is None or std is None:
            raise ValueError(
                "primary_size: normal mode requires positive 'mean' and non-negative 'std'"
            )
        if 3.0 * std >= mean:
            # The engine truncates Normal samples to [mu-3*std, mu+3*std];
            # 3*std >= mean reaches zero and non-positive radii become
            # possible. Refused at the boundary (#460), mirroring the
            # engine's validate() — Fixed/Uniform were never the hole.
            raise ValueError(
                "primary_size: normal std must satisfy 3*std < mean "
                f"(got 3*std = {3.0 * std:g} nm >= mean = {mean:g} nm); "
                "the sampled sizes would reach zero"
            )
        return {"mode": "normal", "mean": mean / center, "std": std / center}
    if mode == "uniform":
        lo = _coerce_positive_finite(primary_size.get("min"))
        hi = _coerce_positive_finite(primary_size.get("max"))
        if lo is None or hi is None or lo > hi:
            raise ValueError(
                "primary_size: uniform mode requires a positive non-empty [min, max]"
            )
        return {"mode": "uniform", "min": lo / center, "max": hi / center}
    raise ValueError(
        f"primary_size: mode must be fixed/normal/uniform, got {mode!r}"
    )
