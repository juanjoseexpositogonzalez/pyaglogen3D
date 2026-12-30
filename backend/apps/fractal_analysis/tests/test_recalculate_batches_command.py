"""#506: recalculation management command for granulated_2012 batches.

Contract (issue #506, R1–R5):
- R1: recalculation uses the DEPLOYED engine (``aglogen_core`` as installed),
  never a historical wheel rebuild.
- R2: it is a write to production — so the command is dry-run by default,
  ``--write`` is explicit, and a ``--write`` pass stamps ``engine_version``
  on every recomputed row and records the recalculation on the batch
  (traceable: batch, engine, date).
- R3: whoever consults a recalculated batch sees that its values changed
  (``recalculated_at`` / ``recalc_reason`` on FraktalBatch, surfaced by the
  API — tested separately in the serializer tests).
- R4: the before/after evidence is produced BEFORE any write (the dry-run
  report).
- R5: non-converged images are reported as such, never imputed.
"""

from __future__ import annotations

import io
import uuid
from typing import Any
from unittest.mock import patch

import aglogen_core
import pytest
from PIL import Image

from apps.accounts.models import User
from apps.fractal_analysis.models import FraktalBatch, FraktalBatchImage


def _make_user() -> User:
    return User.objects.create_user(
        email=f"recalc-{uuid.uuid4()}@example.com",
        password="irrelevant",
    )


def _make_project(user: User) -> Any:
    from apps.projects.models import Project

    return Project.objects.create(name="recalc-cmd", owner=user)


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


def _make_image_row(
    batch: FraktalBatch,
    index: int,
    *,
    quality: str = "converged",
    df: float | None = 1.8,
    engine_version: str = "0.1.0",
) -> FraktalBatchImage:
    return FraktalBatchImage.objects.create(
        batch=batch,
        index=index,
        filename=f"proj_{index:03d}.png",
        azimuth=float(index * 10),
        elevation=0.0,
        fractal_dimension=df,
        prefactor=1.5 if df is not None else None,
        r_squared=0.99 if df is not None else None,
        n_particles_counted=42,
        dpo_used=25.0,
        error="",
        image_png=_make_png(),
        quality=quality,
        engine_version=engine_version,
    )


def _fake_batch_result(df: float | None, quality: str = "converged") -> dict[str, Any]:
    return {
        "index": 0,
        "filename": "proj_000.png",
        "fractal_dimension": df,
        "prefactor": 1.6,
        "r_squared": 0.98,
        "n_particles_counted": 43,
        "rg_nm": 12.5,
        "quality": quality,
        "failure_reason": None,
        "error": None,
    }


@pytest.mark.django_db
class TestRecalculateCommandDryRun:
    """Dry-run is the default and must not write anything (R2/R4)."""

    def test_dry_run_is_the_default_and_writes_nothing(
        self,
    ) -> None:
        from django.core.management import call_command

        user = _make_user()
        project = _make_project(user)
        batch = _make_batch(project, user)
        row = _make_image_row(batch, 0, df=1.5, engine_version="0.1.0")

        with patch.object(
            aglogen_core,
            "analyze_fraktal_batch_per_image_scale",
            return_value={"results": [_fake_batch_result(1.42)]},
        ) as mock_analyze:
            stdout = io.StringIO()
            call_command("recalculate_granulated_batches", stdout=stdout)

        mock_analyze.assert_called()
        row.refresh_from_db()
        # Nothing written: values and stamp unchanged (R2).
        assert row.fractal_dimension == 1.5
        assert row.engine_version == "0.1.0"
        batch.refresh_from_db()
        assert batch.recalculated_at is None
        # The report was produced (R4): before/after values in the output.
        out = stdout.getvalue()
        assert "1.5" in out  # before
        assert "1.42" in out  # after
        assert "0" in out  # counts

    def test_write_is_required_to_persist(
        self,
    ) -> None:
        from django.core.management import call_command

        user = _make_user()
        project = _make_project(user)
        batch = _make_batch(project, user)
        row = _make_image_row(batch, 0, df=1.5, engine_version="0.1.0")

        with patch.object(
            aglogen_core,
            "analyze_fraktal_batch_per_image_scale",
            return_value={"results": [_fake_batch_result(1.42)]},
        ):
            stdout = io.StringIO()
            call_command(
                "recalculate_granulated_batches",
                "--write",
                stdout=stdout,
            )

        row.refresh_from_db()
        # R1/R2: recomputed with the deployed engine, stamped and recorded.
        assert row.fractal_dimension == 1.42
        assert row.engine_version == aglogen_core.version()
        batch.refresh_from_db()
        assert batch.recalculated_at is not None
        assert "Ckf" in batch.recalc_reason


@pytest.mark.django_db
class TestRecalculateCommandScope:
    """--batch-id / --project-id scope the run; voxel batches untouched."""

    def test_batch_id_scopes_the_recalculation(self) -> None:
        from django.core.management import call_command

        user = _make_user()
        project = _make_project(user)
        target = _make_batch(project, user)
        other = _make_batch(project, user)
        row_target = _make_image_row(target, 0, df=1.5)
        row_other = _make_image_row(other, 0, df=2.2)

        def side_effect(
            images: list[Any],
            scales: list[float],
            per_image: bool,
            dpo: float,
            algorithm: str,
            **kwargs: Any,
        ) -> dict[str, Any]:
            return {"results": [_fake_batch_result(1.42) for _ in images]}

        with patch.object(
            aglogen_core,
            "analyze_fraktal_batch_per_image_scale",
            side_effect=side_effect,
        ):
            call_command(
                "recalculate_granulated_batches",
                f"--batch-id={target.id}",
                "--write",
                stdout=io.StringIO(),
            )

        row_target.refresh_from_db()
        row_other.refresh_from_db()
        assert row_target.fractal_dimension == 1.42
        assert row_other.fractal_dimension == 2.2  # untouched: out of scope

    def test_non_converged_rows_are_reported_not_imputed(self) -> None:
        from django.core.management import call_command

        user = _make_user()
        project = _make_project(user)
        batch = _make_batch(project, user)
        _make_image_row(batch, 0, df=1.5)
        _make_image_row(batch, 1, quality="failed", df=None)

        results = [_fake_batch_result(1.42), _fake_batch_result(None, quality="failed")]
        results[1]["fractal_dimension"] = None
        results[1]["error"] = "NoSignChange"

        with patch.object(
            aglogen_core,
            "analyze_fraktal_batch_per_image_scale",
            return_value={"results": results},
        ):
            stdout = io.StringIO()
            call_command(
                "recalculate_granulated_batches",
                f"--batch-id={batch.id}",
                "--write",
                stdout=stdout,
            )

        out = stdout.getvalue()
        # R5: reported as still-failed, never imputed.
        assert "failed" in out.lower()
        row = FraktalBatchImage.objects.get(batch=batch, index=1)
        assert row.fractal_dimension is None
        assert row.quality == "failed"

    def test_one_failing_batch_does_not_abort_the_run(self) -> None:
        """JD-A/JD-B convergent fix: per-batch error isolation."""
        from django.core.management import call_command

        user = _make_user()
        project = _make_project(user)
        good = _make_batch(project, user)
        bad = _make_batch(project, user)
        _make_image_row(good, 0, df=1.5)
        _make_image_row(bad, 0, df=1.5)

        calls: list[int] = []

        def side_effect(
            images: list[Any],
            scales: list[float],
            per_image: bool,
            dpo: float,
            algorithm: str,
            **kwargs: Any,
        ) -> dict[str, Any]:
            # First call (good batch) succeeds; second (bad batch) explodes.
            calls.append(len(calls))
            if len(calls) == 1:
                return {"results": [_fake_batch_result(1.42) for _ in images]}
            raise RuntimeError("engine exploded on this batch")

        with patch.object(
            aglogen_core,
            "analyze_fraktal_batch_per_image_scale",
            side_effect=side_effect,
        ):
            stdout = io.StringIO()
            call_command(
                "recalculate_granulated_batches",
                "--write",
                stdout=stdout,
            )

        out = stdout.getvalue()
        # The bad batch is reported as skipped, the run completes with a
        # TOTAL line, and the good batch WAS written.
        assert "ERROR" in out
        assert "TOTAL:" in out
        assert "batches_failed=1" in out
        good_row = FraktalBatchImage.objects.get(batch=good, index=0)
        assert good_row.fractal_dimension == 1.42
        good.refresh_from_db()
        assert good.recalculated_at is not None

    def test_undecodable_image_becomes_failed_row_not_an_abort(self) -> None:
        """JD-A/JD-B convergent fix: per-image error isolation."""
        from django.core.management import call_command

        user = _make_user()
        project = _make_project(user)
        batch = _make_batch(project, user)
        ok = _make_image_row(batch, 0, df=1.5)
        corrupt = _make_image_row(batch, 1, df=1.5)
        corrupt.image_png = b"not-a-png-at-all"
        corrupt.save(update_fields=["image_png"])

        with patch.object(
            aglogen_core,
            "analyze_fraktal_batch_per_image_scale",
            return_value={
                "results": [
                    _fake_batch_result(1.42),
                    _fake_batch_result(None, quality="failed"),
                ]
            },
        ):
            stdout = io.StringIO()
            call_command(
                "recalculate_granulated_batches",
                f"--batch-id={batch.id}",
                "--write",
                stdout=stdout,
            )

        ok.refresh_from_db()
        corrupt.refresh_from_db()
        assert ok.fractal_dimension == 1.42  # the batch was NOT aborted
        assert corrupt.quality == "failed"
        assert "undecodable" in (corrupt.error or "")
        assert corrupt.fractal_dimension is None  # never imputed

    def test_undecodable_scientific_row_carries_no_fabricated_diagnostics(self) -> None:
        """JD-A round 2: a corrupt scientific-variant row must carry NO
        engine numbers at all — the 1x1 placeholder becomes an all-true
        binary mask and the engine runs a full bisection, so without the
        overlay the row would persist fabricated diagnostics (R5)."""
        from django.core.management import call_command

        user = _make_user()
        project = _make_project(user)
        batch = _make_batch(project, user)
        row = _make_image_row(batch, 0, df=1.5)
        row.analysis_input_variant = "scientific"
        row.png_scientific_bytes = b"corrupt-not-a-png"
        row.save(update_fields=["analysis_input_variant", "png_scientific_bytes"])

        # The engine sees a valid-looking result for the placeholder; the
        # overlay must strip every number regardless.
        fabricated = _fake_batch_result(2.96, quality="failed")
        fabricated["error"] = None  # engine claims no error for the mask
        fabricated["failure_reason"] = "no_sign_change"
        fabricated["bisection_iterations"] = 26
        fabricated["bisection_residual"] = 4.6e-06
        fabricated["df_estimate"] = 2.964565134662691

        with patch.object(
            aglogen_core,
            "analyze_fraktal_batch_per_image_scale",
            return_value={"results": [fabricated]},
        ):
            call_command(
                "recalculate_granulated_batches",
                f"--batch-id={batch.id}",
                "--write",
                stdout=io.StringIO(),
            )

        row.refresh_from_db()
        assert row.quality == "failed"
        assert "undecodable" in (row.error or "")
        assert row.fractal_dimension is None
        # No fabricated diagnostics survive the overlay:
        assert row.failure_reason is None
        assert row.bisection_iterations is None
        assert row.bisection_residual is None
        assert row.df_estimate is None
        assert row.npo_corrected is None

    def test_write_persists_the_engine_resolved_dpo(self) -> None:
        """JD-A/JD-B convergent fix: dpo_used follows the reanalysis
        contract (engine-resolved value, batch fallback)."""
        from django.core.management import call_command

        user = _make_user()
        project = _make_project(user)
        batch = _make_batch(project, user, dpo_used=25.0)
        _make_image_row(batch, 0, df=1.5)

        result = _fake_batch_result(1.42)
        result["dpo_used"] = 31.7  # the engine resolved a different dpo

        with patch.object(
            aglogen_core,
            "analyze_fraktal_batch_per_image_scale",
            return_value={"results": [result]},
        ):
            call_command(
                "recalculate_granulated_batches",
                f"--batch-id={batch.id}",
                "--write",
                stdout=io.StringIO(),
            )

        row = FraktalBatchImage.objects.get(batch=batch, index=0)
        assert row.dpo_used == 31.7  # the dpo this recalc actually used

        # Fallback: no engine-resolved dpo → the batch value stays.
        result2 = _fake_batch_result(1.42)
        result2.pop("dpo_used", None)
        with patch.object(
            aglogen_core,
            "analyze_fraktal_batch_per_image_scale",
            return_value={"results": [result2]},
        ):
            call_command(
                "recalculate_granulated_batches",
                f"--batch-id={batch.id}",
                "--write",
                stdout=io.StringIO(),
            )
        row.refresh_from_db()
        assert row.dpo_used == 25.0


@pytest.mark.django_db
class TestBatchRecalcFields:
    """R3: the batch records the recalculation for the API notice."""

    def test_batch_has_recalc_fields_defaulting_to_none(self) -> None:
        user = _make_user()
        project = _make_project(user)
        batch = _make_batch(project, user)
        assert batch.recalculated_at is None
        assert batch.recalc_reason == ""
