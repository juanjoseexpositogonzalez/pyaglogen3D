"""Known-Df figures and the progressive-by-layers curve (#333).

``GET /api/v1/projects/{project_pk}/fraktal/known-figures/progressive/?figure=sierpinski_carpet&max_level=5``
returns the convergence curve computed by the engine
(``aglogen_core.known_figure_progressive``): per layer the Df measured by box
counting next to the analytic Df, the difference as an explicit error, and the
fit's R². Known figures: ``sierpinski_carpet`` (levels 1..=7) and
``sierpinski_triangle`` (levels 1..=6).
"""

from __future__ import annotations

import uuid

import aglogen_core
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

DEFAULT_FIGURE = "sierpinski_carpet"
DEFAULT_LEVEL = 5
MAX_LEVEL = 7


@api_view(["GET"])  # type: ignore[untyped-decorator]
@permission_classes([IsAuthenticated])  # type: ignore[untyped-decorator]
def known_figures_progressive_view(request: Request, project_pk: uuid.UUID) -> Response:
    """GET .../fraktal/known-figures/progressive/?figure=...&max_level=5"""
    from apps.projects.models import Project

    if not Project.objects.filter(id=project_pk, owner=request.user).exists():
        return Response(
            {"detail": "Project not found"}, status=status.HTTP_404_NOT_FOUND
        )

    figure = str(request.query_params.get("figure", DEFAULT_FIGURE)).strip()
    raw = request.query_params.get("max_level", str(DEFAULT_LEVEL))
    try:
        max_level = int(raw)
    except (TypeError, ValueError):
        return Response(
            {"detail": "max_level must be an integer"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if not (1 <= max_level <= MAX_LEVEL):
        return Response(
            {"detail": f"max_level must be between 1 and {MAX_LEVEL}"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        payload = aglogen_core.known_figure_progressive(figure, max_level)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(payload)
