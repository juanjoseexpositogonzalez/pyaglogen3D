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


@pytest.mark.django_db
def test_reanalyzed_failed_row_gets_the_current_engine_version_stamp() -> None:
    """JD-A-1: in-place re-analysis must refresh the stamp (#508 R2).

    ``reanalyze_failed_images`` recomputes failed rows in place; without an
    explicit ``engine_version`` assignment (and its ``update_fields`` entry)
    the recomputed row keeps the stale — or blank, pre-migration-0015 —
    stamp of whichever build computed it before, while the current build
    recomputed its values: the exact value-misattribution #508 R2 exists
    to prevent.
    """
    from unittest.mock import patch

    from apps.fractal_analysis.services.batch import reanalyze_failed_images

    user = _make_user()
    project = _make_project(user)
    batch = _make_batch(project, user)

    # A failed row stamped by an older engine build (a pre-migration legacy
    # row would carry a blank stamp — same misattribution class).
    FraktalBatchImage.objects.create(
        batch=batch,
        index=0,
        filename="proj_000.png",
        azimuth=0.0,
        elevation=0.0,
        dpo_used=25.0,
        error="Bisection failed",
        image_png=_make_png(),
        analysis_input_variant="presentation",
        quality="failed",
        pixels_per_100nm=500.0,
        engine_version="0.1.0",  # stale stamp from an older build
    )

    fake_engine_payload = {
        "results": [
            {
                "index": 0,
                "fractal_dimension": 1.78,
                "prefactor": 1.5,
                "r_squared": 0.99,
                "n_particles_counted": 40,
                "npo_corrected": 61.4,
                "dpo_used": 25.0,
                "rg_nm": 150.0,
                "error": None,
                "bisection_iterations": 10,
                "bisection_residual": 0.03,
                "failure_reason": "none",
                "df_estimate": None,
                "quality": "converged",
            }
        ],
        "dpo_used": 25.0,
        "autocalibrate_source": "manual",
        "autocalibrate_image_index": None,
    }

    with patch(
        "aglogen_core.analyze_fraktal_batch_per_image_scale",
        return_value=fake_engine_payload,
    ):
        summary = reanalyze_failed_images(batch)

    assert summary["reanalyzed"] == 1
    assert summary["still_failed"] == 0

    row = FraktalBatchImage.objects.get(batch=batch, index=0)
    assert row.engine_version == aglogen_core.version(), (
        "a re-analyzed row must name the engine build that recomputed it — "
        "the in-place update must refresh the traceability stamp, not keep "
        "the stale one from the build that failed"
    )
