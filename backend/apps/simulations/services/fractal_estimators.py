"""#486 — on-demand PH₀ and Ahlfors estimators for one simulation.

Phase 0 measured both at ≤0.01 s on the sizes this repository produces, so
the endpoint answers synchronously (D5). Each estimator is computed on its
own: one refusing says nothing about the other (D4).

The four parameters the caller may move (D6) are exactly the ones Phase 0
showed govern the refusals — with the §7 defaults PH₀ needs ≳200 primaries
and Ahlfors ≳300. Moving them is allowed and reported, because a measure
taken off those defaults approaches the monomer scale and is no longer
comparable with the §7 validation (D7); saying so is the caller's job, and
``defaults`` is how this layer tells them.
"""

from __future__ import annotations

import io
import logging
import math
from typing import Any

import numpy as np

#: The values #467's §7 validation was run with.
DEFAULTS = {
    "m_min": 30,
    "max_fraction": 0.2,
    "min_count": 10,
    "r_max_factor": 0.5,
}

#: Bounds the engine itself would refuse, checked here so the caller gets a
#: 400 naming the field instead of an opaque engine error.
BOUNDS: dict[str, tuple[float, float]] = {
    "m_min": (4, 5000),
    "max_fraction": (0.01, 1.0),
    "min_count": (1, 1000),
    "r_max_factor": (0.01, 10.0),
}


class ParameterError(ValueError):
    """A parameter outside its documented bounds."""


def parse_parameters(raw: Any) -> dict[str, Any]:
    """Validate the caller's overrides and fill in the §7 defaults."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ParameterError("parameters must be an object")

    out: dict[str, Any] = dict(DEFAULTS)
    for key, (lo, hi) in BOUNDS.items():
        if key not in raw or raw[key] is None:
            continue
        value = raw[key]
        if isinstance(value, bool):
            raise ParameterError(f"{key} must be a number")
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ParameterError(f"{key} must be a number") from None
        if not np.isfinite(number) or number < lo or number > hi:
            raise ParameterError(f"{key} must be between {lo} and {hi}")
        out[key] = int(number) if isinstance(DEFAULTS[key], int) else number
    return out


def geometry_centers(geometry: bytes) -> np.ndarray:
    """The monomer centres stored with the simulation."""
    array = np.load(io.BytesIO(geometry))
    return np.ascontiguousarray(np.asarray(array, dtype=float)[:, :3])


def _ph0_block(
    centers: np.ndarray, parameters: dict[str, Any], seed: int | None
) -> dict[str, Any]:
    """PH₀ with the endpoint's arguments; a refusal is an answer (D4)."""
    import aglogen_core

    try:
        r = aglogen_core.ph0_dimension(
            centers,
            1.0,
            None,
            7,
            int(parameters["m_min"]),
            float(parameters["max_fraction"]),
            10,
            seed,
        )
    except ValueError as exc:
        # The engine's sentence reaches the reader verbatim: "no measurement"
        # with its reason is the answer, not a failure to answer.
        return {
            "measured": False,
            "dimension": None,
            "dimension_stderr": None,
            "r2": None,
            "warnings": [],
            "error": str(exc),
        }
    return {
        "measured": True,
        "dimension": r["dimension"],
        "dimension_stderr": r["dimension_stderr"],
        "r2": r["r2"],
        "warnings": list(r.get("warnings", [])),
        "error": None,
    }


def _ahlfors_block(
    centers: np.ndarray,
    parameters: dict[str, Any],
    ph0_dimension: float | None,
    seed: int | None,
) -> dict[str, Any]:
    """Ahlfors with the endpoint's arguments; a refusal is an answer (D4)."""
    import aglogen_core

    try:
        a = aglogen_core.ahlfors_regularity(
            centers,
            None,
            8,
            int(parameters["min_count"]),
            float(parameters["r_max_factor"]),
            True,
            500,
            ph0_dimension,
            seed,
        )
    except ValueError as exc:
        return {
            "measured": False,
            "Q": None,
            "slope_mean": None,
            "slope_std": None,
            "c": None,
            "C": None,
            "regularity_ratio": None,
            "n_centers_dropped": None,
            "warnings": [],
            "error": str(exc),
        }
    return {
        "measured": True,
        "Q": a["Q"],
        "slope_mean": a["slope_mean"],
        "slope_std": a["slope_std"],
        "c": a["c"],
        "C": a["C"],
        # The number that decides whether to trust PH₀ — it travels with
        # the rest instead of being recomputed in the client.
        "regularity_ratio": a["regularity_ratio"],
        "n_centers_dropped": a.get("n_centers_dropped"),
        "warnings": list(a.get("warnings", [])),
        "error": None,
    }


def compute_estimators(
    centers: np.ndarray, parameters: dict[str, Any], seed: int | None = None
) -> dict[str, Any]:
    """Run both estimators, each reporting its own refusal (D4)."""
    ph0 = _ph0_block(centers, parameters, seed)
    ahlfors = _ahlfors_block(
        centers, parameters, ph0["dimension"] if ph0["measured"] else None, seed
    )
    return {
        "ph0": ph0,
        "ahlfors": ahlfors,
        "parameters": parameters,
        "defaults": parameters == DEFAULTS,
        "n_centers": int(centers.shape[0]),
    }


# ── #510: the estimators a batch study computes after each simulation ──────

#: The names a study may list in `fractal_estimators`, in storage order.
ESTIMATOR_NAMES: tuple[str, ...] = ("ph0", "ahlfors", "sandbox", "correlation", "lacunarity")


def validate_estimator_names(value: Any) -> list[str]:
    """A list of distinct known names; every error names the offending value."""
    if not isinstance(value, list):
        raise ValueError(
            f"fractal_estimators must be a list of names, got {type(value).__name__}"
        )
    seen: set[str] = set()
    for name in value:
        if name not in ESTIMATOR_NAMES:
            raise ValueError(
                f"unknown fractal estimator {name!r}; expected any of "
                + ", ".join(ESTIMATOR_NAMES)
            )
        if name in seen:
            raise ValueError(f"fractal estimator {name!r} is listed twice")
        seen.add(name)
    return list(value)


def _refused(exc: BaseException) -> dict[str, Any]:
    return {"measured": False, "error": str(exc)}


def _scalar_block(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "measured": True,
        "dimension": r["dimension"],
        "stderr": r["stderr"],
        "r2": r["r2"],
        "error": None,
    }


def _finite(value: Any) -> Any:
    """JSON-safe copy: a non-finite float becomes None (PostgreSQL jsonb
    rejects NaN, and one NaN would lose every block of the simulation)."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_finite(v) for v in value]
    return value


def compute_selected_estimators(
    centers: np.ndarray, names: list[str]
) -> dict[str, dict[str, Any]]:
    """Compute the listed estimators on the monomer centres.

    PH₀ and Ahlfors use the single-simulation endpoint's arguments
    (`DEFAULTS`, seed 42, Ahlfors fed PH₀'s dimension), so the batch and the
    simulation page give the same number for the same agglomerate; PH₀ also
    runs when only Ahlfors is asked for, because Ahlfors reads it. The other
    three use the binding defaults. Each estimator answers on its own: a
    refusal (`ValueError`) or any unexpected error — a Rust panic included —
    becomes `{"measured": False, "error": ...}` for that estimator only. A
    Celery soft time limit is never swallowed. Non-finite floats are stored
    as None.
    """
    import aglogen_core
    from celery.exceptions import SoftTimeLimitExceeded

    log = logging.getLogger(__name__)
    out: dict[str, dict[str, Any]] = {}

    def guarded(name: str, run: Any) -> dict[str, Any]:
        try:
            block: dict[str, Any] = run()
        except (KeyboardInterrupt, SystemExit, SoftTimeLimitExceeded):
            raise
        except ValueError as exc:
            block = _refused(exc)
        except BaseException as exc:  # noqa: BLE001 - a Rust panic is not an Exception
            log.warning("%s failed: %s", name, exc)
            block = _refused(exc)
        return block

    if "ph0" in names or "ahlfors" in names:
        ph0 = guarded("ph0", lambda: _ph0_block(centers, DEFAULTS, 42))
        if "ph0" in names:
            out["ph0"] = ph0
        if "ahlfors" in names:
            hint = ph0.get("dimension") if ph0.get("measured") else None
            out["ahlfors"] = guarded(
                "ahlfors", lambda: _ahlfors_block(centers, DEFAULTS, hint, 42)
            )

    if "sandbox" in names:
        out["sandbox"] = guarded(
            "sandbox", lambda: _scalar_block(aglogen_core.sandbox_dimension(centers))
        )
    if "correlation" in names:
        out["correlation"] = guarded(
            "correlation",
            lambda: _scalar_block(aglogen_core.correlation_dimension(centers)),
        )

    def lacunarity() -> dict[str, Any]:
        r = aglogen_core.lacunarity(centers)
        values = [float(v) for v in r["lacunarity"]]
        finite = [v for v in values if math.isfinite(v)]
        return {
            "measured": True,
            "box_sizes": [float(v) for v in r["box_sizes"]],
            "lacunarity": values,
            "occupied_boxes": [int(v) for v in r["occupied_boxes"]],
            # The scalar tables and the CSV read (#510): mean Λ over the
            # measured scales.
            "lacunarity_mean": float(np.mean(finite)) if finite else None,
            "error": None,
        }

    if "lacunarity" in names:
        out["lacunarity"] = guarded("lacunarity", lacunarity)

    return {name: _finite(out[name]) for name in ESTIMATOR_NAMES if name in out}
