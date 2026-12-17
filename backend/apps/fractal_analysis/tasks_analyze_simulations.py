"""Direct simulation FRAKTAL analysis task (#456).

Renders the projections server-side (``render_simulation_projections``) and
runs them through the exact same analysis + persistence path the ZIP upload
uses (``_run_batch_sync`` → ``analyze_fraktal_batch_per_image_scale`` →
``persist_batch_results``), creating ONE ``FraktalBatch`` per simulation with
``origin="simulation"`` and ``sim_id`` populated.
"""

from __future__ import annotations

import io as _io
import logging
import time
import uuid as uuid_mod
from typing import Any

from celery import shared_task

logger = logging.getLogger(__name__)


def _decode_png(png_bytes: bytes) -> Any:
    """Decode raw PNG bytes into a grayscale uint8 array."""
    import numpy as np
    from PIL import Image as _Image

    return np.array(_Image.open(_io.BytesIO(png_bytes)).convert("L"), dtype=np.uint8)


def _analyze_one_simulation(
    simulation: Any,
    *,
    mode: str,
    config: dict[str, Any],
    algorithm: str,
    project: Any = None,
    user: Any = None,
) -> dict[str, Any]:
    """Render + analyze + persist ONE simulation. Returns its batch summary."""
    from apps.fractal_analysis.services.simulation_projections import (
        render_simulation_projections,
        simulation_dpo_nm,
    )
    from apps.fractal_analysis.views import _run_batch_sync

    projections = render_simulation_projections(simulation, mode, config)

    # Mirror the ZIP-upload behaviour: the scientific PNG (pre-thresholded
    # binary) is the engine input when present; presentation is the fallback.
    images = [_decode_png(b) for b in projections.presentation_pngs]
    input_variants: list[str] = []
    for i, sci_bytes in enumerate(projections.scientific_pngs):
        if sci_bytes:
            images[i] = _decode_png(sci_bytes)
            input_variants.append("scientific")
        else:
            input_variants.append("presentation")

    per_image_scales = projections.per_image_scales
    scale = max(per_image_scales) if per_image_scales else 0.0
    dpo = simulation_dpo_nm(simulation)

    payload = _run_batch_sync(
        images,
        scale,
        False,  # E3.1: origin=simulation → autocalibrate OFF
        dpo,
        algorithm,
        projections.filenames,
        projections.metadata,
        simulation.id,
        "metadata",  # per-image scale resolved from the render metadata
        project=project,
        user=user,
        zip_filename="",
        per_image_scales=per_image_scales,
        scientific_png_list=list(projections.scientific_pngs),
        input_variants=input_variants,
        origin="simulation",
    )
    return {
        "sim_id": str(simulation.id),
        "batch_id": payload.get("batch_id"),
        "n_images": len(projections.filenames),
    }


@shared_task(  # type: ignore[untyped-decorator]
    bind=True, name="apps.fractal_analysis.tasks.analyze_simulations"
)
def analyze_simulations_task(
    self: Any,
    study_id: str,
    simulation_ids: list[str],
    mode: str,
    config: dict[str, Any],
    algorithm: str = "granulated_2012",
    project_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Render projections for each simulation and analyze them (R2–R4).

    One ``FraktalBatch`` per simulation. A failing simulation lands in
    ``failed_sims`` and the rest continue.
    """
    from apps.accounts.models import User
    from apps.projects.models import Project
    from apps.simulations.models import Simulation

    start = time.monotonic()
    total = len(simulation_ids)
    project = Project.objects.filter(id=project_id).first() if project_id else None
    user = User.objects.filter(id=user_id).first() if user_id else None

    batches: list[dict[str, Any]] = []
    failed_sims: list[dict[str, Any]] = []

    for idx, sim_id in enumerate(simulation_ids):
        if self.request.id:
            self.update_state(
                state="PROGRESS",
                meta={
                    "stage": "rendering",
                    "current": idx,
                    "total": total,
                    "progress": (idx / total) if total else 1.0,
                    "current_sim_id": sim_id,
                },
            )
        try:
            sim = Simulation.objects.get(id=sim_id)
            result = _analyze_one_simulation(
                sim,
                mode=mode,
                config=config,
                algorithm=algorithm,
                project=project,
                user=user,
            )
            batches.append(result)
        except Exception as exc:  # noqa: BLE001 — isolate per-sim failures (R4)
            logger.warning(
                "analyze_simulations: sim %s failed: %s", sim_id, exc, exc_info=True
            )
            failed_sims.append({"sim_id": str(sim_id), "error": str(exc)})

    # Validate UUIDs are well-formed for the caller's report; study_id is
    # accepted for provenance/debugging even though per-sim batches only
    # need the simulation ids.
    try:
        uuid_mod.UUID(str(study_id))
    except ValueError:  # pragma: no cover — validated by the view
        logger.warning("analyze_simulations: non-uuid study_id %r", study_id)

    return {
        "batches": batches,
        "failed_sims": failed_sims,
        "total_sims": total,
        "successful_sims": len(batches),
        "duration_sec": round(time.monotonic() - start, 2),
    }
