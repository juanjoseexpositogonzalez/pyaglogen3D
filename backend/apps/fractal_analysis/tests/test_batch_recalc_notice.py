"""#506 R3: recalculated batches announce themselves through the API.

The batch list and detail endpoints surface ``recalculated_at`` /
``recalc_reason`` so whoever consults a batch whose stored values were
recomputed by the #506 recalculation sees that they changed (and why).
"""

from __future__ import annotations

import io
import uuid
from datetime import timedelta
from typing import Any

import pytest
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.fractal_analysis.models import FraktalBatch


def _make_user() -> User:
    return User.objects.create_user(
        email=f"recalc-notice-{uuid.uuid4()}@example.com",
        password="irrelevant",
    )


def _authed_client(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _make_project(user: User) -> Any:
    from apps.projects.models import Project

    return Project.objects.create(name=f"recalc-notice-{uuid.uuid4()}", owner=user)


def _make_batch(project: Any, user: User, **overrides: Any) -> FraktalBatch:
    defaults: dict[str, Any] = dict(
        project=project,
        created_by=user,
        algorithm="granulated_2012",
        calibration_source="metadata",
        pixels_per_100nm=500.0,
        dpo_used=25.0,
    )
    defaults.update(overrides)
    return FraktalBatch.objects.create(**defaults)


def _make_png(size: int = 32) -> bytes:
    buf = io.BytesIO()
    Image.new("L", (size, size), 128).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.django_db
class TestBatchRecalcNotice:
    def test_detail_of_recalculated_batch_carries_the_notice(self) -> None:
        from django.utils import timezone

        user = _make_user()
        project = _make_project(user)
        when = timezone.now() - timedelta(hours=1)
        batch = _make_batch(
            project,
            user,
            recalculated_at=when,
            recalc_reason="Recalculated with the corrected Ckf (#493, 2026-12)",
        )

        response = _authed_client(user).get(
            f"/api/v1/projects/{project.id}/fraktal/batches/{batch.id}/"
        )
        assert response.status_code == 200
        data = response.json()
        # R3: the notice rides with the batch payload.
        assert data["recalculated_at"] is not None
        assert "Ckf" in data["recalc_reason"]
        assert data["recalculated_at"].startswith(when.isoformat()[:19])

    def test_detail_of_untouched_batch_has_null_notice(self) -> None:
        user = _make_user()
        project = _make_project(user)
        batch = _make_batch(project, user)

        response = _authed_client(user).get(
            f"/api/v1/projects/{project.id}/fraktal/batches/{batch.id}/"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["recalculated_at"] is None
        assert data["recalc_reason"] is None

    def test_list_carries_the_notice_per_batch(self) -> None:
        from django.utils import timezone

        user = _make_user()
        project = _make_project(user)
        recalced = _make_batch(
            project, user, recalculated_at=timezone.now(), recalc_reason="Ckf fix"
        )
        _make_batch(project, user)  # untouched sibling

        response = _authed_client(user).get(
            f"/api/v1/projects/{project.id}/fraktal/batches/"
        )
        assert response.status_code == 200
        results = response.json()["results"]
        by_id = {r["id"]: r for r in results}
        assert by_id[str(recalced.id)]["recalculated_at"] is not None
        assert by_id[str(recalced.id)]["recalc_reason"] == "Ckf fix"
        untouched = [r for r in results if r["id"] != str(recalced.id)][0]
        assert untouched["recalculated_at"] is None
        assert untouched["recalc_reason"] is None
