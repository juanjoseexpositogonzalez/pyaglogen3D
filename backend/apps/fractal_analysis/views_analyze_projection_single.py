"""Direct single-simulation FRAKTAL flow endpoint (#472, S4 + S5).

``POST /api/v1/projects/{project_pk}/simulations/{sim_pk}/fraktal/analyze-projections/``

Validates the request with the same options the export panel already
offers (reused from #456's study flow: grid az/el step, fibonacci n,
img_size) and enqueues ``analyze_projection_single_task`` — one
``FraktalBatch`` for THIS simulation, no study required, no ZIP export
or upload involved.
"""

from __future__ import annotations

from typing import Any

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from .views_analyze_simulations import (
    MAX_SYNC_IMAGES,
    MAX_TOTAL_IMAGES,
    VALID_ALGORITHMS,
    VALID_MODES,
    _parse_config,
    _view_count,
)

# S4: the same R5 cap as #456, adapted to a single simulation.
MAX_VIEWS = MAX_TOTAL_IMAGES


@api_view(["POST"])  # type: ignore[untyped-decorator]
@permission_classes([IsAuthenticated])  # type: ignore[untyped-decorator]
def analyze_projection_single_view(
    request: Request, project_pk: str, sim_pk: str
) -> Response:
    """S4/S5: validate + enqueue the direct single-simulation analysis."""
    from apps.projects.models import Project
    from apps.simulations.models import Simulation, SimulationStatus

    project = Project.objects.filter(id=project_pk, owner=request.user).first()
    if project is None:
        return Response(
            {"detail": "Project not found"}, status=status.HTTP_404_NOT_FOUND
        )
    # S4: the simulation must exist in THIS project (a loose simulation
    # outside any study is the whole point of #472).
    sim = Simulation.objects.filter(id=sim_pk, project=project).first()
    if sim is None:
        return Response(
            {"detail": "Simulation not found"}, status=status.HTTP_404_NOT_FOUND
        )
    if sim.status != SimulationStatus.COMPLETED or sim.geometry is None:
        return Response(
            {"detail": "Simulation is not completed or has no geometry"},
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

    total_views = _view_count(mode, config)
    if total_views > MAX_VIEWS:
        return Response(
            {
                "detail": (
                    f"Too many projections requested ({total_views} > {MAX_VIEWS})"
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    from kombu.exceptions import OperationalError

    from .tasks_analyze_simulations import analyze_projection_single_task

    task_kwargs: dict[str, Any] = {
        "sim_id": str(sim.id),
        "mode": mode,
        "config": config,
        "algorithm": algorithm,
        "project_id": str(project.id),
        "user_id": str(request.user.id),
    }
    try:
        task = analyze_projection_single_task.delay(  # pyright: ignore[reportFunctionMemberAccess]
            **task_kwargs
        )
        return Response(
            {
                "job_id": task.id,
                "status": "queued",
                "total_views": total_views,
            },
            status=status.HTTP_202_ACCEPTED,
        )
    except OperationalError:
        # Broker unavailable: mirror #456 — run synchronously only for the
        # small payloads the ZIP path also runs inline (<= 30 images).
        import logging

        logger = logging.getLogger(__name__)
        logger.warning(
            "Celery broker unavailable for analyze_projection_single (%d views)",
            total_views,
        )
        if total_views > MAX_SYNC_IMAGES:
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
            result = analyze_projection_single_task(  # pyright: ignore[reportFunctionMemberAccess]
                **task_kwargs
            )
        except Exception as exc:  # noqa: BLE001 — surface as 400 per sibling paths
            logger.exception("Synchronous analyze_projection_single fallback failed")
            return Response(
                {"detail": f"Projection analysis failed: {exc!s}"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"status": "done", **result}, status=status.HTTP_200_OK)
