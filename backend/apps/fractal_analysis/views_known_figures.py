"""Known-Df figures and the progressive-by-layers curve (#333).

``GET /api/v1/projects/{project_pk}/fraktal/known-figures/progressive/?max_level=5``
returns the 2D Sierpiński-carpet convergence curve computed by the engine
(``aglogen_core.known_figures_progressive``): per layer the Df measured by box
counting next to the analytic Df, the difference as an explicit error, and the
fit's R².
"""

from __future__ import annotations

import aglogen_core
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

MAX_LEVEL = 7
DEFAULT_LEVEL = 5


@api_view(["GET"])  # type: ignore[untyped-decorator]
@permission_classes([IsAuthenticated])  # type: ignore[untyped-decorator]
def known_figures_progressive_view(request: Request, project_pk: str) -> Response:
    """GET .../fraktal/known-figures/progressive/?max_level=5"""
    from apps.projects.models import Project

    if not Project.objects.filter(id=project_pk, owner=request.user).exists():
        return Response(
            {"detail": "Project not found"}, status=status.HTTP_404_NOT_FOUND
        )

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

    payload = aglogen_core.known_figures_progressive(max_level)
    return Response(payload)
