"""#506: recalculate granulated_2012 batch images with the deployed engine.

Production recalculation command for the #493 Ckf correction (issue #506).
The stored ``df``/``kf``/``rg``/``npo`` values of the affected
``granulated_2012`` batches were computed with the inflated ``Ckf``; this
command recomputes every image with the **deployed** engine (R1 — never a
historical wheel) and stamps ``engine_version`` on each recomputed row, the
same traceability rule #508 established.

R2 — it is a write to production, so:
- the default run is a **dry run**: it recomputes, reports before/after per
  image and per batch, and writes nothing;
- ``--write`` is required to persist, and records ``recalculated_at`` +
  ``recalc_reason`` on each touched batch so whoever consults it sees the
  values changed (R3, surfaced by the API).

R5 — non-converged rows are reported as such (``still_failed`` /
  ``failed_before``, ``gained_df`` / ``lost_df``), never imputed.

Scope: ``algorithm='granulated_2012'`` batches (the #493 measured subject);
``--batch-id`` or ``--project-id`` narrow it. The ``voxel_2018`` batches are
out of scope by contract.
"""

from __future__ import annotations

import argparse
import io
import uuid
from typing import Any

# Same note as persist_batch_results/reanalyze_failed_images: the engine
# is imported at call time so the deployed build is the one that runs.
import aglogen_core  # noqa: E402
import numpy as np
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from PIL import Image

from apps.fractal_analysis.models import FraktalBatch, FraktalBatchImage
from apps.fractal_analysis.services.json_safe import json_safe_float

DEFAULT_REASON = (
    "Recalculated with the corrected Ckf (#493, 2026-12): stored df/kf were "
    "computed with the inflated prefactor"
)

# The fields a recompute refreshes — the same set reanalyze_failed_images
# maintains, plus the traceability stamp.
_UPDATE_FIELDS = [
    "fractal_dimension",
    "prefactor",
    "r_squared",
    "n_particles_counted",
    "rg_nm",
    "quality",
    "df_estimate",
    "npo_corrected",
    "bisection_iterations",
    "bisection_residual",
    "failure_reason",
    "engine_version",
]


class Command(BaseCommand):
    help = (
        "Recompute granulated_2012 batch images with the deployed engine "
        "(#493 Ckf correction). Dry-run by default; --write persists."
    )

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--write",
            action="store_true",
            help="Persist the recomputed values (default: dry-run report only).",
        )
        parser.add_argument(
            "--batch-id",
            type=uuid.UUID,
            default=None,
            help="Restrict to a single batch (UUID).",
        )
        parser.add_argument(
            "--project-id",
            type=uuid.UUID,
            default=None,
            help="Restrict to one project's batches (UUID).",
        )
        parser.add_argument(
            "--reason",
            type=str,
            default=DEFAULT_REASON,
            help="Recalculation reason recorded on the batch (R3).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        write: bool = bool(options["write"])
        batch_id = options["batch_id"]
        project_id = options["project_id"]
        reason: str = str(options["reason"] or DEFAULT_REASON)

        batches = FraktalBatch.objects.filter(algorithm="granulated_2012")
        if batch_id is not None:
            batches = batches.filter(id=batch_id)
        if project_id is not None:
            batches = batches.filter(project_id=project_id)
        batches = batches.order_by("created_at")

        mode = "WRITE" if write else "DRY-RUN (no writes; pass --write to persist)"
        self.stdout.write(
            f"#506 recalculation — engine {aglogen_core.version()} — {mode}"
        )
        if not write:
            self.stdout.write(
                "Dry run: recomputed values are reported but NOT persisted."
            )

        analyze = aglogen_core.analyze_fraktal_batch_per_image_scale

        total_images = 0
        total_changed = 0
        total_failed_before = 0
        total_failed_after = 0
        total_gained = 0
        total_lost = 0

        for batch in batches:
            rows = list(FraktalBatchImage.objects.filter(batch=batch).order_by("index"))
            if not rows:
                continue

            # Reuse the SAME inputs the app persists: the row's own variant
            # and scale (per-image fallback to the batch broadcast, exactly
            # like reanalyze_failed_images / the #493 recalc script).
            images: list[np.ndarray] = []
            scales: list[float] = []
            variants: list[str] = []
            for row in rows:
                variant = row.analysis_input_variant or "presentation"
                variants.append(variant)
                if variant == "scientific" and row.png_scientific_bytes:
                    raw = bytes(row.png_scientific_bytes)
                else:
                    raw = bytes(row.image_png)
                images.append(
                    np.array(Image.open(io.BytesIO(raw)).convert("L"), dtype=np.uint8)
                )
                scales.append(
                    float(row.pixels_per_100nm)
                    if row.pixels_per_100nm is not None
                    else float(batch.pixels_per_100nm)
                )

            rust_result = analyze(
                images,
                scales,
                batch.autocalibrate_source == "per_image",
                batch.dpo_used,
                batch.algorithm,
                input_variants=variants,
            )
            results: list[dict[str, Any]] = rust_result.get("results", [])

            batch_changed = 0
            batch_failed_before = 0
            batch_failed_after = 0
            batch_gained = 0
            batch_lost = 0

            with transaction.atomic():
                for row, result in zip(rows, results, strict=True):
                    old_df = row.fractal_dimension
                    new_df = json_safe_float(  # type: ignore[no-untyped-call]
                        result.get("fractal_dimension")
                    )
                    new_quality = (
                        "failed"
                        if result.get("error")
                        else (result.get("quality") or "converged")
                    )
                    old_failed = old_df is None
                    new_failed = new_df is None

                    changed = old_df != new_df or row.quality != new_quality
                    if old_failed and not new_failed:
                        batch_gained += 1
                    elif not old_failed and new_failed:
                        batch_lost += 1
                    if old_failed:
                        batch_failed_before += 1
                    if new_failed:
                        batch_failed_after += 1
                    if changed:
                        batch_changed += 1

                    self.stdout.write(
                        f"  img {row.index:>4} ({row.filename}): "
                        f"df {old_df if old_df is not None else '—'} → "
                        f"{new_df if new_df is not None else '—'} "
                        f"[{row.quality} → {new_quality}]"
                    )

                    if write:
                        row.fractal_dimension = new_df
                        row.prefactor = json_safe_float(  # type: ignore[no-untyped-call]
                            result.get("prefactor")
                        )
                        row.r_squared = json_safe_float(  # type: ignore[no-untyped-call]
                            result.get("r_squared")
                        )
                        row.n_particles_counted = result.get("n_particles_counted")
                        row.rg_nm = json_safe_float(  # type: ignore[no-untyped-call]
                            result.get("rg_nm")
                        )
                        row.quality = new_quality
                        row.df_estimate = json_safe_float(  # type: ignore[no-untyped-call]
                            result.get("df_estimate")
                        )
                        row.npo_corrected = json_safe_float(  # type: ignore[no-untyped-call]
                            result.get("npo_corrected")
                        )
                        row.bisection_iterations = result.get("bisection_iterations")
                        row.bisection_residual = json_safe_float(  # type: ignore[no-untyped-call]
                            result.get("bisection_residual")
                        )
                        row.failure_reason = result.get("failure_reason")
                        row.engine_version = aglogen_core.version()
                        row.error = result.get("error") or ""
                        row.save(update_fields=_UPDATE_FIELDS + ["error"])

                if write:
                    # Recompute the 7 aggregate columns over the full row set
                    # (same populations as persist_batch_results).
                    all_rows = list(FraktalBatchImage.objects.filter(batch=batch))
                    df_values = [
                        r.fractal_dimension
                        for r in all_rows
                        if r.fractal_dimension is not None
                    ]
                    batch.n_images = len(all_rows)
                    batch.n_successful = len(df_values)
                    if df_values:
                        arr = np.array(df_values, dtype=np.float64)
                        batch.mean_df = float(np.mean(arr))
                        batch.std_df = float(np.std(arr, ddof=0))
                        batch.median_df = float(np.median(arr))
                        batch.min_df = float(np.min(arr))
                        batch.max_df = float(np.max(arr))
                    else:
                        batch.mean_df = None
                        batch.std_df = None
                        batch.median_df = None
                        batch.min_df = None
                        batch.max_df = None
                    batch.recalculated_at = timezone.now()
                    batch.recalc_reason = reason[:255]
                    batch.save(
                        update_fields=[
                            "n_images",
                            "n_successful",
                            "mean_df",
                            "std_df",
                            "median_df",
                            "min_df",
                            "max_df",
                            "recalculated_at",
                            "recalc_reason",
                        ]
                    )

            self.stdout.write(
                f"batch {batch.id} ({batch.n_images} images): "
                f"changed={batch_changed} still_failed={batch_failed_after} "
                f"failed_before={batch_failed_before} "
                f"gained_df={batch_gained} lost_df={batch_lost}"
            )
            total_images += len(rows)
            total_changed += batch_changed
            total_failed_before += batch_failed_before
            total_failed_after += batch_failed_after
            total_gained += batch_gained
            total_lost += batch_lost

        self.stdout.write(
            f"TOTAL: batches={batches.count()} images={total_images} "
            f"changed={total_changed} still_failed={total_failed_after} "
            f"failed_before={total_failed_before} "
            f"gained_df={total_gained} lost_df={total_lost}"
        )
        if not write:
            self.stdout.write(
                "Dry run complete — nothing was written. Re-run with --write "
                "to persist."
            )
