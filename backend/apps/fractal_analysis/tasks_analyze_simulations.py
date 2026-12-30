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
from typing import Any

from celery import shared_task

logger = logging.getLogger(__name__)


def _decode_png(png_bytes: bytes) -> Any:
    """Decode raw PNG bytes into a grayscale uint8 array."""
    import numpy as np
    from PIL import Image as _Image

    return np.array(_Image.open(_io.BytesIO(png_bytes)).convert("L"), dtype=np.uint8)


# #512: "all" requests are worked through in tandas of this many simulations.
TANDA_SIZE = 50


def _analyze_one_simulation(
    simulation: Any,
    *,
    mode: str,
    config: dict[str, Any],
    algorithm: str,
    project: Any = None,
    user: Any = None,
    progress_callback: Any = None,
) -> dict[str, Any]:
    """Render + analyze + persist ONE simulation. Returns its batch summary."""
    from apps.fractal_analysis.services.simulation_projections import (
        render_simulation_projections,
        simulation_dpo_nm,
    )
    from apps.fractal_analysis.views import _run_batch_sync

    projections = render_simulation_projections(
        simulation, mode, config, progress_callback=progress_callback
    )

    # Mirror the ZIP-upload behaviour: the scientific PNG (pre-thresholded
    # binary) is the engine input when present; presentation is the fallback.
    # Decode each image exactly once (scientific preferred).
    images = []
    input_variants: list[str] = []
    for pres_bytes, sci_bytes in zip(
        projections.presentation_pngs, projections.scientific_pngs, strict=True
    ):
        if sci_bytes:
            images.append(_decode_png(sci_bytes))
            input_variants.append("scientific")
        else:
            images.append(_decode_png(pres_bytes))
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
        # R-DELTA-E3: the sim dpo default reports calibration_source "manual".
        "manual",
        project=project,
        user=user,
        zip_filename="",
        per_image_scales=per_image_scales,
        scientific_png_list=list(projections.scientific_pngs),
        input_variants=input_variants,
        origin="simulation",
        # #512: recorded so a later run can tell "same configuration".
        projection_mode=mode,
        projection_config=config,
    )
    return {
        "sim_id": str(simulation.id),
        "batch_id": payload.get("batch_id"),
        "n_images": len(projections.filenames),
    }


@shared_task(  # type: ignore[untyped-decorator]
    bind=True, name="apps.fractal_analysis.tasks.analyze_projection_single"
)
def analyze_projection_single_task(
    self: Any,
    sim_id: str,
    mode: str,
    config: dict[str, Any],
    algorithm: str = "granulated_2012",
    project_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Render + analyze ONE simulation (#472, S2 — no study required).

    The same pipeline as the study flow, for a single simulation taken
    straight from its own page: ``_analyze_one_simulation`` renders the
    projections server-side, runs the FRAKTAL batch with
    ``origin="simulation"`` and the simulation's dpo hint, and persists
    one ``FraktalBatch``.

    The dpo hint resolves via ``simulation_dpo_nm`` ->
    ``get_primary_particle_diameter_nm``: the scalar
    ``primary_particle_diameter_nm`` key (where the application mirrors
    the #460 distribution center for polydisperse runs), falling back to
    the legacy radius × 2 and then to a 50 nm default. Parameters that
    carry only ``primary_size`` (an API-authored simulation, say) get
    the fallback — the center equivalence relies on the application
    mirroring the center into the scalar key (JD472-B-004).
    """
    import time

    from apps.accounts.models import User
    from apps.projects.models import Project
    from apps.simulations.models import Simulation, SimulationStatus

    start = time.monotonic()
    project = Project.objects.filter(id=project_id).first() if project_id else None
    user = User.objects.filter(id=user_id).first() if user_id else None

    # Defence in depth: the view already validated membership + status;
    # the task re-scopes to the project it was enqueued for (#456 pattern).
    sim = Simulation.objects.filter(id=sim_id, project=project).first()
    if sim is None or sim.status != SimulationStatus.COMPLETED or sim.geometry is None:
        raise ValueError(
            f"Simulation {sim_id} is not completed or has no geometry"
        )

    # S3: per-view progress (#456 shape). The render callback drives the
    # task's PROGRESS states; rendering dominates the runtime. The state
    # with progress=1.0 is NOT emitted by the callback: the render loop
    # finishes before the analysis phase, so a 1.0 at render completion
    # would claim success while the FRAKTAL engine still runs (JD472-A-002).
    last_total: list[int] = []

    def _progress(done: int, total: int) -> None:
        if total > 0:
            last_total[:] = [total]
        if not self.request.id:
            return
        if done >= total:
            # Final state: emitted only after the batch is created below.
            return
        self.update_state(
            state="PROGRESS",
            meta={
                "stage": "analyzing",
                "current": done,
                "total": total,
                "progress": done / total,
            },
        )

    result = _analyze_one_simulation(
        sim,
        mode=mode,
        config=config,
        algorithm=algorithm,
        project=project,
        user=user,
        progress_callback=_progress,
    )
    if self.request.id and last_total:
        total_views = last_total[0]
        self.update_state(
            state="PROGRESS",
            meta={
                "stage": "analyzing",
                "current": total_views,
                "total": total_views,
                "progress": 1.0,
            },
        )
    return {
        "batches": [result],
        "failed_sims": [],
        "total_sims": 1,
        "successful_sims": 1,
        "duration_sec": round(time.monotonic() - start, 2),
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

    def _progress(current: int) -> None:
        if not self.request.id:
            return
        self.update_state(
            state="PROGRESS",
            meta={
                "stage": "analyzing",
                "current": current,
                "total": total,
                "progress": (current / total) if total else 1.0,
            },
        )

    batches: list[dict[str, Any]] = []
    failed_sims: list[dict[str, Any]] = []

    _progress(0)
    # #512: work in tandas of TANDA_SIZE — one query loads a tanda's
    # simulations; progress still counts single simulations.
    loaded: dict[str, Any] = {}
    load_error: str | None = None
    for idx, sim_id in enumerate(simulation_ids):
        if idx % TANDA_SIZE == 0:
            tanda = simulation_ids[idx : idx + TANDA_SIZE]
            # Re-scope to the study the task was enqueued for (defence in
            # depth: the view already validated membership). A failed load
            # fails this tanda's simulations, never the whole job.
            try:
                loaded = {
                    str(s.id): s
                    for s in Simulation.objects.filter(id__in=tanda, studies__id=study_id)
                }
                load_error = None
            except Exception as exc:  # noqa: BLE001 — isolate like a per-sim failure
                loaded, load_error = {}, str(exc)
        try:
            if load_error is not None:
                raise RuntimeError(load_error)
            sim = loaded.get(str(sim_id))
            if sim is None:
                raise ValueError(f"Simulation {sim_id} is not in study {study_id}")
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
        _progress(idx + 1)

    return {
        "batches": batches,
        "failed_sims": failed_sims,
        "total_sims": total,
        "successful_sims": len(batches),
        "duration_sec": round(time.monotonic() - start, 2),
    }
