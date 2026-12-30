"""#512: the FRAKTAL batches of a simulation, as a study reads them.

A simulation batch (``origin="simulation"``) is *finished* when its row
exists with at least one successful projection: the row is written only
after the engine ran. It has the *same configuration* as a request when the
algorithm, the projection mode and the normalized config all match. A batch
made before #512 stores no projection config; it counts when its algorithm
matches (persona decision, 2026-12-30).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

import numpy as np

from apps.fractal_analysis.models import FraktalBatch, FraktalBatchImage


def _same_config(batch: FraktalBatch, mode: str, config: dict[str, Any]) -> bool:
    if not batch.projection_mode:
        return True  # made before #512: the algorithm match decides
    return batch.projection_mode == mode and batch.projection_config == config


def latest_finished_batches(
    sim_ids: Iterable[uuid.UUID | str],
    *,
    algorithm: str | None = None,
    mode: str | None = None,
    config: dict[str, Any] | None = None,
) -> dict[uuid.UUID, FraktalBatch]:
    """The newest finished simulation batch per simulation.

    With ``algorithm``/``mode``/``config``, only a batch with that
    configuration counts; without them, the newest finished batch of any
    configuration.
    """
    batches = FraktalBatch.objects.filter(
        sim_id__in=list(sim_ids), origin="simulation", n_successful__gt=0
    ).order_by("-created_at")
    if algorithm is not None:
        batches = batches.filter(algorithm=algorithm)
    found: dict[uuid.UUID, FraktalBatch] = {}
    for batch in batches:
        assert batch.sim_id is not None
        if batch.sim_id in found:
            continue
        if mode is not None and not _same_config(batch, mode, config or {}):
            continue
        found[batch.sim_id] = batch
    return found


def batch_medians(batch: FraktalBatch) -> tuple[float | None, float | None]:
    """Median Df and median kf over the batch's successful projections."""
    return medians_by_batch([batch])[batch.id]


def medians_by_batch(
    batches: Iterable[FraktalBatch],
) -> dict[uuid.UUID, tuple[float | None, float | None]]:
    """``batch_medians`` for many batches with one query for their kf values.

    Df is the batch's stored median over its successful projections; kf is
    the median of the successful projections' prefactors, ``None`` when none
    has one.
    """
    batches = list(batches)
    kf: dict[uuid.UUID, list[float]] = {batch.id: [] for batch in batches}
    rows = FraktalBatchImage.objects.filter(
        batch__in=batches, fractal_dimension__isnull=False, prefactor__isnull=False
    ).values_list("batch_id", "prefactor")
    for batch_id, value in rows:
        if value is not None:
            kf[batch_id].append(float(value))
    return {
        batch.id: (
            batch.median_df,
            float(np.median(np.array(kf[batch.id], dtype=np.float64)))
            if kf[batch.id]
            else None,
        )
        for batch in batches
    }


def normalize_fraktal_config(raw: Any) -> dict[str, Any] | None:
    """Validate a study's ``fraktal_config`` like an analyze-simulations request.

    ``None`` stays ``None``. Otherwise returns ``{algorithm, mode, config}``
    with the config normalized by ``_parse_config`` (#456/#497, both grid
    forms) and at most ``MAX_TOTAL_IMAGES`` projections per simulation.
    Raises ``ValueError`` naming the problem.
    """
    from apps.fractal_analysis.views_analyze_simulations import (
        MAX_TOTAL_IMAGES,
        VALID_ALGORITHMS,
        VALID_MODES,
        _parse_config,
        _view_count,
    )

    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("fraktal_config must be an object or null")
    algorithm = raw.get("algorithm", "granulated_2012")
    if algorithm not in VALID_ALGORITHMS:
        raise ValueError(f"algorithm must be one of {list(VALID_ALGORITHMS)}")
    mode = raw.get("mode", "grid")
    if mode not in VALID_MODES:
        raise ValueError(f"mode must be one of {list(VALID_MODES)}")
    config, error = _parse_config(mode, raw.get("config"))
    if error is not None or config is None:
        raise ValueError(error or "Invalid config")
    views = _view_count(mode, config)
    if views > MAX_TOTAL_IMAGES:
        raise ValueError(
            f"fraktal_config renders {views} projections per simulation; "
            f"the limit is {MAX_TOTAL_IMAGES}"
        )
    return {"algorithm": algorithm, "mode": mode, "config": config}
