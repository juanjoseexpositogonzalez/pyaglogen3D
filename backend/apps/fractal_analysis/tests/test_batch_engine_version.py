"""#508 R2: FRAKTAL batch rows must persist the engine version that computed them.

The batch route (sync ``_run_batch_sync`` / async ``analyze_fraktal_batch_task``
/ in-place re-analysis) persists ``FraktalBatch`` + ``FraktalBatchImage`` rows.
Migration 0015 adds the ``engine_version`` column to ``FraktalBatchImage``
(additive, blank for legacy rows) and ``persist_batch_results`` stamps it with
``aglogen_core.version()`` on every persist, so the #493 §3 finding never
recurs: a recalculation never has to rebuild historical wheels per commit to
know which engine computed a batch.
"""

from __future__ import annotations

import io
import uuid
from typing import Any

import aglogen_core
import pytest
from PIL import Image

from apps.accounts.models import User
from apps.fractal_analysis.models import FraktalBatch, FraktalBatchImage


def _make_user() -> User:
    return User.objects.create_user(
        email=f"batch-version-{uuid.uuid4()}@example.com",
        password="irrelevant",
    )


def _make_project(user: User) -> Any:
    from apps.projects.models import Project

    return Project.objects.create(name="batch-engine-version", owner=user)


def _make_batch(project: Any, user: User) -> FraktalBatch:
    return FraktalBatch.objects.create(
        project=project,
        created_by=user,
        algorithm="granulated_2012",
        calibration_source="metadata",
        pixels_per_100nm=500.0,
        dpo_used=25.0,
    )


def _make_png(size: int = 32) -> bytes:
    buf = io.BytesIO()
    Image.new("L", (size, size), 128).save(buf, format="PNG")
    return buf.getvalue()


def _make_image_results(n: int) -> list[dict[str, Any]]:
    return [
        {
            "index": i,
            "filename": f"proj_{i:03d}.png",
            "azimuth": float(i * 10),
            "elevation": 0.0,
            "fractal_dimension": 1.70 + 0.01 * i,
            "prefactor": 1.5,
            "r_squared": 0.99,
            "n_particles_counted": 42,
            "error": None,
        }
        for i in range(n)
    ]


@pytest.mark.django_db
def test_persisted_batch_rows_carry_the_engine_version_that_computed_them() -> None:
    """Each per-image row names the engine build that computed it (#508 R2)."""
    from apps.fractal_analysis.services.batch import persist_batch_results

    user = _make_user()
    project = _make_project(user)
    batch = _make_batch(project, user)
    image_results = _make_image_results(3)
    png_list = [_make_png() for _ in range(3)]

    persist_batch_results(batch, image_results, png_list, dpo_used=25.0)

    img = FraktalBatchImage.objects.get(batch=batch, index=0)
    # getattr: the column does not exist yet, so the attribute resolves to
    # None and the assertion fails — the RED this file documents.
    assert getattr(img, "engine_version", None) == aglogen_core.version(), (
        "a persisted batch row must name the engine that computed it — the "
        "traceability #508 requires on every saved result"
    )
