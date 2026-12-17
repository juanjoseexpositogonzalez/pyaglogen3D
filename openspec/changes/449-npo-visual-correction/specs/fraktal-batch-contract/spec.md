# Delta: fraktal-batch-contract

## MODIFIED Requirements

### Requirement: R6. Per-image result shape

**GIVEN** a batch job completes (sync or async),
**WHEN** per-image results are assembled,
**THEN** each entry MUST contain exactly: `filename`, `azimuth`, `elevation`, `fractal_dimension`, `prefactor`, `r_squared`, `n_particles_counted`, `calibration_used: {pixels_per_100nm, dpo_nm}`,
**AND** `azimuth` / `elevation` are pulled from `metadata.directions[]` matched by filename when available, else `null`,
**AND** `fractal_dimension`, `prefactor`, `r_squared`, `n_particles_counted` MAY be `null` when the analyzer cannot produce a value,
**AND** entries are sourced from the DB-backed `FraktalBatchImage` rows persisted per `fraktal-batch-persistence` (no JSON-on-disk file is read or written),
**AND** each entry MUST additionally contain:
- `quality: enum (converged | approximate | excluded | failed)` — NEVER null
- `quality_score: float [0.0, 1.0]` — 0.0 for excluded/failed; derived from residual
- `bisection_iterations: int | null` — null when engine did not surface the value
- `bisection_residual: float | null` — null for failed/excluded images without residual data
- `failure_reason: enum (no_sign_change | kf_negative | iteration_limit | none) | null` —
  null for images where the engine crashed without categorizing the failure; `none` for converged
- `df_estimate: float | null` — best Df approximation even if not converged; null when no
  estimate is computable (e.g., no_sign_change)
- `npo_corrected: float | null` (#449) — scale-free occlusion correction of the reported
  visual count: `npo_corrected = npo_visual · exp(a0 + a1·x1 + a2·x2 + a3·df)` with
  x1 = ln(Ap/Apo_used), x2 = ln(2·rg2d/dpo_used), coefficients calibrated out-of-sample on the
  #434 corpus. Non-null ONLY for successful granulated-2012 analyses whose features fall
  inside the calibration domain (x1 ∈ [1.2949, 5.9433], x2 ∈ [0.3550, 3.7014],
  df ∈ [1.3760, 2.1454] — post-#452 refit); null for voxel-2018, failed images, and out-of-domain inputs
  (callers MUST report the count as uncalibrated when null — never silently substitute the
  raw count). `n_particles_counted` keeps its exact semantics (the raw visual detector
  count) and `npo_limit` remains the only rejection route.

Quality classification:
- `converged`: residual < 0.1 (CONVERGENCE_THRESHOLD)
- `approximate`: 0.1 ≤ residual ≤ EXCLUDED_RESIDUAL_THRESHOLD (1.0, configurable)
- `excluded`: residual > 1.0 OR failure_reason = no_sign_change
- `failed`: failure_reason = kf_negative OR engine crash

`quality_score` is derived from residual: `max(0.0, 1.0 - residual / EXCLUDED_RESIDUAL_THRESHOLD)`,
clamped to [0.0, 1.0]; always 0.0 for excluded/failed.

(Previously: R6 did not include `quality`, `quality_score`, `bisection_iterations`,
`bisection_residual`, `failure_reason`, `df_estimate`, or `npo_corrected`. `fractal_dimension` was the only
Df-related field.)

#### Scenario 6.1 — Image matched to metadata direction
- **Expected**: `azimuth` and `elevation` populated from `metadata.directions[i]`.

#### Scenario 6.2 — Converged image fields
- **Input**: converged image with residual 0.04, iterations 12, Df 1.82.
- **Expected**: `quality = "converged"`, `quality_score ≈ 0.96`, `bisection_iterations = 12`,
  `bisection_residual = 0.04`, `failure_reason = "none"`, `df_estimate = 1.82`.

#### Scenario 6.3 — Approximate image (residual 0.5)
- **Input**: image with residual 0.5 < 1.0 threshold.
- **Expected**: `quality = "approximate"`, `quality_score = 0.5`, `bisection_residual = 0.5`,
  `failure_reason = "iteration_limit"`, `df_estimate` is non-null, `fractal_dimension = null`.

#### Scenario 6.4 — Excluded image (no_sign_change)
- **Input**: image where bisection failed with no_sign_change error.
- **Expected**: `quality = "excluded"`, `quality_score = 0.0`, `failure_reason = "no_sign_change"`,
  `df_estimate = null`, `fractal_dimension = null`, `bisection_residual = null`.

#### Scenario 6.5 — Failed image (kf_negative)
- **Input**: image where bisection raised kf_negative error.
- **Expected**: `quality = "failed"`, `quality_score = 0.0`, `failure_reason = "kf_negative"`,
  `df_estimate = null`, `fractal_dimension = null`.

#### Scenario 6.6 — Engine crash (no category)
- **Input**: image where the engine panicked or raised an uncategorized exception.
- **Expected**: `quality = "failed"`, `failure_reason = null` (not `"none"` — null indicates
  no category was surfaced by the engine).

#### Scenario 6.7 — In-domain granulated-2012 image carries npo_corrected
- **Input**: successful granulated-2012 analysis whose features fall inside the calibration
  domain.
- **Expected**: `npo_corrected` is a non-null float ≥ 0; `n_particles_counted` still carries
  the raw visual count (both fields present, neither replaces the other).

#### Scenario 6.8 — Out-of-domain or non-granulated image carries null npo_corrected
- **Input**: image whose features fall outside the calibration domain, a voxel-2018 result,
  or a failed analysis.
- **Expected**: `npo_corrected = null`; `n_particles_counted` unchanged; no rejection occurs
  because of the null (only `npo_limit` rejects).

### Requirement: R7. Batch statistics

**GIVEN** `N ≥ 1` per-image results,
**WHEN** batch statistics are computed,
**THEN** the response includes: `{n_images, n_successful, mean_df, std_df, median_df, q1_df, q3_df, min_df, max_df}`,
**AND** `mean_df` is computed ONLY over entries with `quality = "converged"` (NOT approximate),
**AND** the response MUST additionally include:
- `n_converged: int` — count of images with `quality = "converged"`
- `n_approximate: int` — count of images with `quality = "approximate"`
- `n_excluded: int` — count of images with `quality = "excluded"`
- `n_failed: int` — count of images with `quality = "failed"`
- `mean_df_inclusive: float | null` — mean Df computed over `converged + approximate`
  images; null when both counts are zero
- `npo_corrected: {mean, std, median, min, max}` (#449) — the per-batch view-mean
  aggregation of the occlusion-corrected counts, computed over entries with non-null
  `npo_corrected`; the block's values are all null when no image carries a correction
**AND** if `n_converged = 0`, `mean_df` is `null`,
**AND** `mean_df_inclusive` is `null` when `n_converged + n_approximate = 0`,
**AND** if `n_successful = 1` and that image is converged, `std_df = 0`.

(Previously: `mean_df` was computed over ALL entries with non-null `fractal_dimension`,
including approximate results. This delta narrows `mean_df` to converged-only and
introduces `mean_df_inclusive` for the broader aggregate.)

#### Scenario 7.1 — All-converged batch (N=10)
- **Input**: 10 images all with `quality = "converged"`.
- **Expected**: `n_converged = 10`, `n_approximate = 0`, `n_excluded = 0`, `n_failed = 0`,
  `mean_df` computed over all 10, `mean_df_inclusive = mean_df` (same set).

#### Scenario 7.2 — Mixed quality batch
- **Input**: batch of 10: 6 converged (mean Df 1.80), 2 approximate (mean Df 1.71), 1 excluded, 1 failed.
- **Expected**: `n_converged = 6`, `n_approximate = 2`, `n_excluded = 1`, `n_failed = 1`,
  `mean_df` is mean of the 6 converged values only,
  `mean_df_inclusive` is mean of the 8 (converged + approximate) values,
  `mean_df ≠ mean_df_inclusive`.

#### Scenario 7.3 — All-failed batch
- **Input**: batch where all images have `quality = "failed"` or `"excluded"`.
- **Expected**: `n_converged = 0`, `n_approximate = 0`, `mean_df = null`, `mean_df_inclusive = null`,
  `n_excluded + n_failed = N`.

#### Scenario 7.4 — Converged-only, single image
- **Input**: N=1, one converged image with Df 1.75.
- **Expected**: `mean_df = 1.75`, `std_df = 0`, `mean_df_inclusive = 1.75`.

#### Scenario 7.5 — All-approximate batch
- **Input**: batch of 5 images all with `quality = "approximate"`.
- **Expected**: `n_converged = 0`, `n_approximate = 5`, `mean_df = null` (no converged),
  `mean_df_inclusive` is mean of the 5 approximate df_estimate values.

#### Scenario 7.6 — npo_corrected view-mean aggregation
- **Input**: batch of 4 where 3 images carry non-null `npo_corrected` and 1 carries null.
- **Expected**: `npo_corrected.mean` is the mean of the 3 non-null values only,
  `npo_corrected.min`/`max` over the same population; the null image contributes nothing
  (excluded, not zero).

#### Scenario 7.7 — No image carries a correction
- **Input**: batch where every image has `npo_corrected = null` (legacy rows, all-voxel,
  or all out-of-domain).
- **Expected**: the `npo_corrected` block is present with all values null; no error;
  other stats blocks unaffected.
