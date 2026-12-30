"""Direct simulation FRAKTAL flow endpoint (#456, R1 + R5).

``POST /api/v1/projects/{project_pk}/studies/{study_pk}/fraktal/analyze-simulations/``

Validates the request, resolves the projection config (same options the
export panel already offers: grid az/el step, fibonacci n, img_size) and
enqueues ``analyze_simulations_task`` — one ``FraktalBatch`` per simulation.

#497: ``grid`` takes either of two forms, never both and never half of one.

- Count form ``{n_az, n_el}`` — the engine's R1 grid, ``n_az·(n_el−2)+2``
  directions with both poles emitted once. Strict integers bounded by
  ``GRID_MAX_AZ`` / ``GRID_MAX_EL`` (360 × 181): that is one direction per
  whole degree, and projection filenames round to whole degrees, so a finer
  grid would collide on names.
- Step form ``{az_step, el_step}`` — the pre-existing sweep over
  ``az ∈ [0, 360)`` and ``el ∈ [-90, 90]``, no pole dedup, steps bounded by
  ``GRID_STEP_MIN`` / ``GRID_STEP_MAX``.

The two grids are not interchangeable (30°/30° is 84 directions with repeated
poles; ``n_az=12, n_el=7`` is 62), which is why a config carrying keys from
both forms is a 400 rather than a precedence rule.
"""

from __future__ import annotations

from typing import Any

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.simulations.services.projection import (
    GRID_STEP_MAX,
    GRID_STEP_MIN,
    parse_points_grid,
)

MAX_SIMULATIONS = 50
MAX_TOTAL_IMAGES = 2000
MAX_SYNC_IMAGES = 30  # same inline limit as the ZIP path (views.py n<=30)
VALID_MODES = ("grid", "fibonacci")
VALID_ALGORITHMS = ("granulated_2012", "voxel_2018")
DEFAULT_IMG_SIZE = 512
DEFAULT_AZ_STEP = 30.0
DEFAULT_EL_STEP = 30.0
DEFAULT_FIB_N = 50


def _parse_config(mode: str, raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Validate + normalize the projection config (defaults filled in)."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        return None, "config must be an object"

    try:
        img_size = int(raw.get("img_size", DEFAULT_IMG_SIZE))
    except (TypeError, ValueError):
        return None, "Invalid img_size"
    if img_size < 64 or img_size > 2048:
        return None, "img_size must be between 64 and 2048"

    config: dict[str, Any] = {"img_size": img_size}
    if mode == "fibonacci":
        try:
            n = int(raw.get("n", DEFAULT_FIB_N))
        except (TypeError, ValueError):
            return None, "Invalid n"
        if n < 1 or n > 200:
            return None, "n must be between 1 and 200"
        config["n"] = n
    else:
        has_points = "n_az" in raw or "n_el" in raw
        has_steps = "az_step" in raw or "el_step" in raw
        if has_points and has_steps:
            return None, (
                "mode=grid config must use either n_az/n_el or "
                "az_step/el_step, not both"
            )
        if has_points:
            # #497: grid by number of points (R1: poles deduplicated). Same
            # validator the batch serializer and the single export use.
            pair, err = parse_points_grid(raw)
            if err is not None or pair is None:
                return None, err or "Invalid grid config"
            config["n_az"], config["n_el"] = pair
        else:
            for key, default in (
                ("az_step", DEFAULT_AZ_STEP),
                ("el_step", DEFAULT_EL_STEP),
            ):
                try:
                    value = float(raw.get(key, default))
                except (TypeError, ValueError):
                    return None, f"Invalid {key}"
                if not (GRID_STEP_MIN <= value <= GRID_STEP_MAX):
                    return None, f"{key} must be in [1, 360]"
                config[key] = value
    return config, None


def _view_count(mode: str, config: dict[str, Any]) -> int:
    """Direction count WITHOUT materialising the list (R5 cap first).

    Replays the exact float accumulation of ``_compute_directions`` (steps are
    bounded to >= 1 so both loops are tiny) — an arithmetic ceil/floor mirror
    drifts by one ring for non-integer steps like ``360/13`` (JD2-B-001).
    """
    if mode == "fibonacci":
        return int(config["n"])
    if "n_az" in config and "n_el" in config:
        # #497: grid by number of points — R1 dedups the poles.
        return int(config["n_az"]) * (int(config["n_el"]) - 2) + 2
    az_step = float(config["az_step"])
    el_step = float(config["el_step"])
    n_el = 0
    el = -90.0
    while el <= 90.0:
        n_el += 1
        el += el_step
    n_az = 0
    az = 0.0
    while az < 360.0:
        n_az += 1
        az += az_step
    return n_az * n_el


@api_view(["POST"])  # type: ignore[untyped-decorator]
@permission_classes([IsAuthenticated])  # type: ignore[untyped-decorator]
def analyze_simulations_view(
    request: Request, project_pk: str, study_pk: str
) -> Response:
    """R1: validate + enqueue the direct simulation FRAKTAL analysis."""
    from apps.projects.models import Project
    from apps.simulations.models import ParametricStudy, Simulation, SimulationStatus

    project = Project.objects.filter(id=project_pk, owner=request.user).first()
    if project is None:
        return Response(
            {"detail": "Project not found"}, status=status.HTTP_404_NOT_FOUND
        )
    study = ParametricStudy.objects.filter(id=study_pk, project=project).first()
    if study is None:
        return Response({"detail": "Study not found"}, status=status.HTTP_404_NOT_FOUND)

    raw_ids = request.data.get("simulation_ids")
    # #512: "all" = every completed simulation of the study, resolved below.
    whole_study = raw_ids == "all"
    if not whole_study and (not isinstance(raw_ids, list) or not raw_ids):
        return Response(
            {"detail": "simulation_ids must be a non-empty list"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    # #512: `force: false` skips simulations already analyzed with the same
    # configuration. It is the default for "all"; an explicit list keeps the
    # #456 behaviour unless `force` is sent.
    raw_force = request.data.get("force")
    if raw_force is not None and not isinstance(raw_force, bool):
        return Response(
            {"detail": "force must be a boolean"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    skip_done = raw_force is False or (raw_force is None and whole_study)
    # Preserve order, drop duplicates.
    sim_ids: list[str] = []
    if not whole_study:
        assert isinstance(raw_ids, list)
        for sid in raw_ids:
            text = str(sid)
            if text not in sim_ids:
                sim_ids.append(text)
        if len(sim_ids) > MAX_SIMULATIONS:
            return Response(
                {"detail": f"Maximum {MAX_SIMULATIONS} simulations per job"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        study_sim_ids = {str(s) for s in study.simulations.values_list("id", flat=True)}
        foreign = [sid for sid in sim_ids if sid not in study_sim_ids]
        if foreign:
            return Response(
                {"detail": f"Some simulation_ids do not belong to study {study.id}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

    mode = str(request.data.get("mode", "grid")).strip().lower()
    if mode not in VALID_MODES:
        return Response(
            {"detail": f"Invalid mode: {mode}. Use 'grid' or 'fibonacci'."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    config, config_error = _parse_config(mode, request.data.get("config"))
    if config_error is not None or config is None:
        return Response(
            {"detail": config_error or "Invalid config"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    algorithm = str(request.data.get("algorithm", "granulated_2012")).strip().lower()
    if algorithm not in VALID_ALGORITHMS:
        return Response(
            {"detail": f"Unknown algorithm: {algorithm}"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if whole_study:
        sim_ids = [
            str(sid)
            for sid in study.simulations.filter(
                status=SimulationStatus.COMPLETED, geometry__isnull=False
            )
            .order_by("created_at")
            .values_list("id", flat=True)
        ]
    skipped = 0
    if skip_done:
        from .services.simulation_batches import latest_finished_batches

        done = {
            str(sid)
            for sid in latest_finished_batches(
                sim_ids, algorithm=algorithm, mode=mode, config=config
            )
        }
        skipped = sum(1 for sid in sim_ids if sid in done)
        sim_ids = [sid for sid in sim_ids if sid not in done]
    # The new key only appears in the new request shapes (S7: #456 unchanged).
    new_shape = whole_study or raw_force is not None
    extra: dict[str, Any] = {"skipped": skipped} if new_shape else {}
    if not sim_ids:
        return Response(
            {
                "status": "done",
                "batches": [],
                "failed_sims": [],
                "total_sims": 0,
                "successful_sims": 0,
                "total_images": 0,
                **extra,
            },
            status=status.HTTP_200_OK,
        )

    views = _view_count(mode, config)
    total_images = views * len(sim_ids)
    # #512: "all" is capped per simulation, like a study's fraktal_config;
    # the task works through it in tandas.
    if whole_study and views > MAX_TOTAL_IMAGES:
        return Response(
            {
                "detail": (
                    f"Too many projections per simulation ({views} > "
                    f"{MAX_TOTAL_IMAGES})"
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )
    if not whole_study and total_images > MAX_TOTAL_IMAGES:
        return Response(
            {
                "detail": (
                    f"Too many projections requested ({total_images} > "
                    f"{MAX_TOTAL_IMAGES})"
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # "all" already holds only completed simulations with geometry; an
    # explicit list is checked without loading the geometry blobs.
    ready = (
        set(sim_ids)
        if whole_study
        else {
            str(sid)
            for sid in Simulation.objects.filter(
                id__in=sim_ids, status=SimulationStatus.COMPLETED, geometry__isnull=False
            ).values_list("id", flat=True)
        }
    )
    not_ready = [sid for sid in sim_ids if sid not in ready]
    if not_ready:
        return Response(
            {
                "detail": (
                    "Some simulations are not completed or have no geometry: "
                    + ", ".join(not_ready)
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    from kombu.exceptions import OperationalError

    from .tasks_analyze_simulations import analyze_simulations_task

    task_kwargs: dict[str, Any] = {
        "study_id": str(study.id),
        "simulation_ids": sim_ids,
        "mode": mode,
        "config": config,
        "algorithm": algorithm,
        "project_id": str(project.id),
        "user_id": str(request.user.id),
    }
    try:
        task = analyze_simulations_task.delay(  # pyright: ignore[reportFunctionMemberAccess]
            **task_kwargs
        )
        return Response(
            {
                "job_id": task.id,
                "status": "queued",
                "total_sims": len(sim_ids),
                "total_images": total_images,
                **extra,
            },
            status=status.HTTP_202_ACCEPTED,
        )
    except OperationalError:
        # Broker unavailable: run synchronously only for the small payloads
        # the ZIP path also runs inline (<= 30 images); a larger request
        # retries later instead of hanging a web worker (JD2-A-002).
        import logging

        logger = logging.getLogger(__name__)
        logger.warning(
            "Celery broker unavailable for analyze_simulations (%d images)",
            total_images,
        )
        if total_images > MAX_SYNC_IMAGES:
            return Response(
                {
                    "detail": (
                        "Analysis queue unavailable. Retry once the worker "
                        "queue is back — this request exceeds the inline limit "
                        f"({MAX_SYNC_IMAGES} images)."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        try:
            result = analyze_simulations_task(  # pyright: ignore[reportFunctionMemberAccess]
                **task_kwargs
            )
        except Exception as exc:  # noqa: BLE001 — surface as 400 per sibling paths
            logger.exception("Synchronous analyze_simulations fallback failed")
            return Response(
                {"detail": f"Batch analysis failed: {exc!s}"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"status": "done", **result, **extra}, status=status.HTTP_200_OK)
