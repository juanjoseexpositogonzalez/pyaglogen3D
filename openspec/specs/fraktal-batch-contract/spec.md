# Spec: fraktal-batch-contract

## Purpose
New capability defining the observable contract for FRAKTAL batch analysis. Covers ZIP ingestion, metadata-driven auto-calibration, per-image dpo calibration, sync/async execution boundary, progress reporting, per-image result shape, batch statistics, histogram binning, simulation comparison, and the Sorensen educational note.

Context: see `../proposal.md` for scope and affected areas; see `../explore.md` for background.

This spec describes **observable behavior** — what a caller sees in HTTP responses, polling payloads, and the results view — not internal implementation.

## Requirements

### Requirement: R1. Batch endpoint accepts ZIP with pyaglogen metadata

**GIVEN** a caller uploads a ZIP previously produced by pyaglogen3D's projection export,
**AND** the ZIP contains `metadata.json` with `parameters.pixels_per_100nm` present and positive,
**WHEN** the batch endpoint processes the upload,
**THEN** the scale for each image MUST be taken from `directions[i].pixels_per_100nm` when that
field is present in the corresponding `directions[]` entry (new-mode ZIP),
**AND** when `directions[i].pixels_per_100nm` is absent for an entry (legacy-mode ZIP), the
top-level `parameters.pixels_per_100nm` is broadcast to that image (legacy fallback — no
parse error, no calibration failure),
**AND** `calibration_source: "metadata"` is reported in both cases,
**AND** the response body includes `calibration_source: "metadata"`.

(Previously: only `parameters.pixels_per_100nm` was read and applied uniformly to every
image; per-image `directions[i].pixels_per_100nm` did not exist.)

#### Scenario 1.1 — New-mode ZIP: per-image scales consumed
- **Input**: ZIP from `mode=grid, n_az=10, n_el=5` (32 directions) where each `directions[i].pixels_per_100nm` has a distinct value (non-spherical aggregate).
- **Expected**: Each of the 32 analyzer calls receives its own per-image scale; `calibration_source = "metadata"`.

#### Scenario 1.2 — Legacy ZIP: top-level broadcast
- **Input**: ZIP with `metadata.parameters.pixels_per_100nm = 38.5` and NO per-direction `pixels_per_100nm` fields.
- **Expected**: Batch runs with scale 38.5 broadcast to all images; `calibration_source = "metadata"`.

#### Scenario 1.3 — Mixed ZIP (partial per-direction)
- **Input**: ZIP where some `directions[i]` have `pixels_per_100nm` and some do not.
- **Expected**: Entries WITH the field use their individual scale; entries WITHOUT it fall back to `parameters.pixels_per_100nm`; no HTTP 400.

#### Scenario 1.4 — Metadata present but top-level scale non-positive
- **Input**: ZIP where `metadata.parameters.pixels_per_100nm = 0`.
- **Expected**: Metadata treated as missing; fallback path per R2 applies.

### Requirement: R2. Fallback to manual calibration when metadata missing or invalid

**GIVEN** a ZIP without `metadata.json` OR with missing/invalid `parameters.pixels_per_100nm`,
**WHEN** the batch endpoint is called,
**THEN** the request MUST supply either a positive `pixels_per_100nm` OR `autocalibrate_dpo: true` in the request body,
**AND** the response body includes `calibration_source: "manual"` or `calibration_source: "autocalibrate"` accordingly,
**AND** if neither is supplied, the endpoint returns HTTP 400 with a clear error message.

#### Scenario 2.1 — Legacy ZIP with no metadata, user supplies scale
- **Input**: ZIP lacking `metadata.json`; body `pixels_per_100nm = 40.0`.
- **Expected**: HTTP 200/202; `calibration_source = "manual"`.

#### Scenario 2.2 — Metadata present but no `parameters.pixels_per_100nm`
- **Input**: ZIP whose `metadata.json` lacks the key; body `autocalibrate_dpo: true`.
- **Expected**: `calibration_source = "autocalibrate"`; dpo determined per R3.

#### Scenario 2.3 — Metadata scale is negative
- **Input**: ZIP where `pixels_per_100nm = -1`; body omits scale and omits flag.
- **Expected**: HTTP 400; error names the missing scale/flag.

#### Scenario 2.4 — No metadata and user omits both
- **Input**: Legacy ZIP; body has neither `pixels_per_100nm` nor `autocalibrate_dpo`.
- **Expected**: HTTP 400 with actionable message.

### Requirement: R3. Per-image dpo auto-calibration for the batch

**GIVEN** batch mode with `autocalibrate_dpo: true`,
**WHEN** the orchestrator prepares the batch,
**THEN** `estimate_particles_and_dpo` SHALL be called on **each image** with that image's own scale, resolving a per-image dpo,
**AND** each image's analyzer call uses that image's resolved dpo,
**AND** when an image's particles cannot be resolved, that image SHALL fall back to the request's `dpo_hint` when a positive hint exists — otherwise the image records a per-image error naming the missing hint (the batch continues; no batch-level failure arises from calibration),
**AND** the batch-level `dpo_used` field carries the starting `dpo_hint`, while each per-image result's `dpo_used` carries the dpo that image actually used,
**AND** `autocalibrate_source` is `"per_image"` with `autocalibrate_image_index` null (no single calibration frame).

#### Scenario 3.1 — Happy path
- **Input**: Batch of 20 identical images; each image calibrates to `dpo = 25.5`.
- **Expected**: All 20 analyzer calls use `dpo = 25.5`; each result reports `dpo_used = 25.5`; `autocalibrate_source = "per_image"`.

#### Scenario 3.2 — Retry on middle image
- **Input**: Batch of 31 images where image 5's particles cannot be resolved; the rest calibrate cleanly.
- **Expected**: No retry is needed on any single calibration frame — image 5's analyzer call uses `dpo_hint` (its `dpo_used` equals the hint), the batch completes with 31 results, and the other 30 images use their own calibrations.

#### Scenario 3.3 — Double failure
- **Input**: Batch where NO image's particles can be resolved (all calibration attempts fail).
- **Expected**: Every image falls back to `dpo_hint`; the batch completes (per-image analyzer failures are captured in each result's `error` per R6, not as a batch-level 400). The batch-level `dpo_used` equals the hint and `autocalibrate_source = "per_image"`.

#### Scenario 3.4 — Single-image batch
- **Input**: `N = 1` with `autocalibrate_dpo: true`.
- **Expected**: `estimate_particles_and_dpo` called once on that image; its dpo used for the single analyzer call — the observable is unchanged from the previous contract.

### Requirement: R4. Sync execution path for N ≤ 30

**GIVEN** a ZIP containing `N ≤ 30` valid images,
**WHEN** the endpoint processes it,
**THEN** the response MUST be HTTP 200 with the full batch results body,
**AND** the body MUST contain: per-image results array (R6), batch statistics (R7), histogram data when applicable (R8), and comparison data when applicable (R9).

#### Scenario 4.1 — Minimal sync batch (`N=1`)
- **Expected**: 200 with one entry in results array; stats reflect single value.

#### Scenario 4.2 — Sync boundary (`N=30`)
- **Expected**: 200 with all 30 results; no `job_id` returned.

#### Scenario 4.3 — Typical sync batch (`N=12`)
- **Expected**: 200 with 12 results; response completes inline.

### Requirement: R5. Async execution path for N > 30

**GIVEN** a ZIP containing `N > 30` valid images,
**WHEN** the endpoint is called,
**THEN** the response MUST be HTTP 202 with body `{job_id}`,
**AND** the polling endpoint `GET /api/v1/fraktal-status/{job_id}/` MUST return:
- during execution: `{status: "processing", progress: <float 0.0–1.0>, current: <int>, total: <int>, stage: "autocalibrate" | "analyzing" | "aggregating"}`,
- on success: `{status: "done", batch_id: <uuid>, results_url: <string>}`,
- on failure: `{status: "failed", error: <string>}`,
**AND** `progress` MUST advance at least once per completed image,
**AND** `results_url` points at the new DB-backed batch detail endpoint `/api/v1/projects/{project_pk}/fraktal/batches/{batch_id}/`.

(Previously: success payload was `{status, results_url}` only; results lived in JSON-on-disk.)

#### Scenario 5.1 — Async boundary (`N=31`)
- **Expected**: 202 with `job_id`; polling reaches `status: "done"` with `batch_id` populated and `results_url` resolves the new DB-backed batch endpoint.

#### Scenario 5.2 — Mid-size async (`N=100`)
- **Expected**: Status transitions through `autocalibrate` → `analyzing` → `aggregating`; `progress` reaches 1.0 at completion; final payload includes `batch_id`.

#### Scenario 5.3 — Stress async (`N=500`)
- **Expected**: Runs to completion without timeout; progress increments per image; `batch_id` returned at done.

#### Scenario 5.4 — Failure during run
- **Expected**: Polling returns `{status: "failed", error: "..."}`; `batch_id` absent; error message non-empty.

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

### Requirement: R8. Histogram data uses Freedman–Diaconis with Sturges fallback

**GIVEN** `n_successful` Df values in a batch,
**WHEN** histogram data is prepared,
**THEN**:
- for `n_successful ≥ 10`, bin width SHALL use Freedman–Diaconis (`bin_width = 2·IQR/N^(1/3)`) and `rule_used = "freedman_diaconis"`,
- for `5 ≤ n_successful < 10`, Sturges rule is used and `rule_used = "sturges"`,
- for `n_successful < 5`, the histogram block is omitted entirely from the response.

#### Scenario 8.1 — Freedman–Diaconis path (`n_successful=20`)
- **Expected**: `histogram = {bin_edges, counts, rule_used: "freedman_diaconis"}`; `counts.length + 1 = bin_edges.length`.

#### Scenario 8.2 — Sturges fallback (`n_successful=9`)
- **Expected**: `histogram.rule_used = "sturges"`.

#### Scenario 8.3 — Sturges boundary (`n_successful=5`)
- **Expected**: `histogram.rule_used = "sturges"`; histogram block present.

#### Scenario 8.4 — Below threshold (`n_successful=4`)
- **Expected**: Response body has no `histogram` key; table-only UI.

### Requirement: R9. Simulation comparison data

**GIVEN** a batch result is assembled,
**WHEN** comparison data is prepared,
**THEN** the response MUST include a `comparison` block with `{sim_id, sim_target_df, sim_box_counting_df, batch_mean_df, batch_std_df, sorensen_note}`,
**AND** `sim_id` MUST be resolved in this precedence:
1. explicit `sim_id` in the request body (manual override),
2. otherwise, the UUID parsed from a ZIP filename matching `{uuid}_projections.zip` linked to an existing `Simulation`,
3. otherwise, `null`,
**AND** `sim_target_df` is read from `Simulation.parameters.target_df` (nullable),
**AND** `sim_box_counting_df` is read from `Simulation.metrics.fractal_dimension` (nullable),
**AND** when the resolved simulation no longer exists, `sim_id`, `sim_target_df`, `sim_box_counting_df` are `null` and the response includes a warning.

#### Scenario 9.1 — Filename auto-link
- **Input**: ZIP `550e8400-e29b-41d4-a716-446655440000_projections.zip`, simulation exists.
- **Expected**: `sim_id` populated; `sim_target_df` and `sim_box_counting_df` populated from that simulation.

#### Scenario 9.2 — Filename does not match pattern
- **Input**: ZIP `mybatch.zip`; no `sim_id` in body.
- **Expected**: `sim_id = null`; `sim_target_df = null`; `sim_box_counting_df = null`; `batch_mean_df` still present.

#### Scenario 9.3 — Manual override
- **Input**: ZIP `550e8400-...._projections.zip` (sim A exists); body `sim_id = <sim B uuid>`.
- **Expected**: Comparison uses sim B, not sim A.

#### Scenario 9.4 — Linked simulation deleted
- **Input**: Filename UUID no longer corresponds to any simulation.
- **Expected**: `sim_id = null`; response contains `warning` describing the missing simulation; batch stats still present.

### Requirement: R10. Legacy single-image FRAKTAL endpoint unchanged

**GIVEN** the pre-existing endpoint `POST /api/v1/fractal-analysis/` for single-image analysis,
**WHEN** it is called after this change ships,
**THEN** its request shape, response shape, and validation errors SHALL remain byte-for-byte identical to the pre-change behavior.

#### Scenario 10.1 — Existing contract preserved
- **Expected**: All existing `FraktalAnalysis` endpoint tests pass unchanged.

### Requirement: R11. Sorensen educational note in comparison card

**GIVEN** a batch response with a non-null `comparison` block (R9),
**WHEN** the results view renders the comparison card,
**THEN** the card MUST include the exact text:

> "Note: 2D projection fractal dimension is systematically lower than the 3D aggregate Df (Sorensen 1992). Typical gap: 0.1–0.3. This is expected and does NOT indicate simulation error."

**AND** this text is always present whenever the comparison card is shown.

#### Scenario 11.1 — Comparison card always includes the note
- **Input**: Any batch with resolved `comparison` block.
- **Expected**: Rendered card contains the exact Sorensen note string.

#### Scenario 11.2 — No comparison, no note
- **Input**: Batch where R9 produces `comparison = null` (or equivalent hidden state).
- **Expected**: Comparison card is not rendered; Sorensen note does not appear.

---

### Requirement: R-DELTA-C. Engine batch function accepts per-image `Vec<f64>` scales or single broadcast float

**GIVEN** the FRAKTAL batch engine function `analyze_fraktal_batch`,
**WHEN** called from the Python binding layer,
**THEN** it MUST accept a `Vec<f64>` of per-image scale values (one per image in the batch),
**AND** it MUST also accept a single `f64` value in the legacy-broadcast form, silently
expanding it to `[scale; N]` for all N images before the first analyzer call,
**AND** when `Vec<f64>` is provided with length ≠ N (batch image count), the call MUST fail
with a clear error (scale vector length mismatch),
**AND** the single-float legacy form MUST NOT require any caller-side migration — existing
call sites passing a single float continue to work without change.

#### Scenario C.1 — Per-image Vec accepted
- GIVEN a batch of 8 images with scales `[42.1, 41.8, 43.0, 40.5, 44.2, 41.0, 42.9, 43.5]`
- WHEN `analyze_fraktal_batch` is called with the Vec
- THEN each image is analyzed with its own scale value; per-image `calibration_used.pixels_per_100nm` reflects each image's value

#### Scenario C.2 — Legacy single-float broadcast
- GIVEN a legacy batch call passing a single `f64 = 38.5`
- WHEN `analyze_fraktal_batch` is invoked
- THEN the engine internally broadcasts `[38.5; N]` for all N images; results match a Vec call with the same repeated value

#### Scenario C.3 — Vec length mismatch is rejected
- GIVEN a batch of 10 images with a `Vec<f64>` of length 9
- WHEN `analyze_fraktal_batch` is called
- THEN the call returns an error describing the length mismatch; no analyzer calls are made

---

### Requirement: R-DELTA-D. ZIP unpacking: prefer scientific PNG per direction when available; fall back to presentation

**GIVEN** a ZIP is ingested by the FRAKTAL batch task,
**WHEN** the task selects the bytes to feed the FRAKTAL analyzer for direction `i`,
**THEN** the task MUST use `png_scientific_bytes` from the persisted `FraktalBatchImage` row when
that field is non-NULL (i.e., the ZIP contained a binary-thresholded scientific PNG for that direction),
**AND** when `png_scientific_bytes` is NULL (legacy ZIP or direction with no scientific file), the
task MUST fall back silently to `png_bytes` (presentation PNG),
**AND** this selection MUST be recorded as `analysis_input_variant: "scientific"` or
`"presentation"` respectively in the persisted row and in the drill-down response,
**AND** the fallback is silent — no HTTP 4xx, no logged error, no change to calibration fields,
**AND** `calibration_source`, per-image metrics, and batch statistics are unaffected by which
variant was selected.

(Previously: R-DELTA-D specified that scientific bytes were used to feed the analyzer — but the
variant selection was not recorded and the field `analysis_input_variant` did not exist. This
delta adds variant tracking.)

#### Scenario D.1 — Scientific PNG present: used as analyzer input

- GIVEN a new-mode ZIP where `png_scientific_bytes` is non-NULL for direction `i`
- WHEN the batch task processes direction `i`
- THEN the bytes fed to the FRAKTAL engine are from `png_scientific_bytes` (binary-thresholded, no AA halo)
- AND `analysis_input_variant = "scientific"` is persisted for that row

#### Scenario D.2 — Legacy ZIP: presentation PNG used as fallback

- GIVEN a legacy ZIP where `png_scientific_bytes` is NULL for direction `i`
- WHEN the batch task processes direction `i`
- THEN the bytes fed to the FRAKTAL engine are from `png_bytes` (presentation PNG)
- AND `analysis_input_variant = "presentation"` is persisted for that row
- AND no error is raised

#### Scenario D.3 — Fallback is silent for mixed-mode ZIP

- GIVEN a ZIP where direction 0 has scientific bytes but direction 1 does not
- WHEN the batch task processes both directions
- THEN direction 0 uses scientific bytes with `analysis_input_variant = "scientific"`
- AND direction 1 uses presentation bytes with `analysis_input_variant = "presentation"`
- AND no error or warning is emitted for the mixed state; both rows are persisted normally

#### Scenario D.4 — analysis_input_variant is always present in drill-down

- GIVEN any `FraktalBatchImage` row (new or legacy)
- WHEN the drill-down endpoint is called
- THEN `analysis_input_variant` MUST be present in the response body
- AND its value is `"scientific"` or `"presentation"` (never null, never omitted)

### Requirement: R-DELTA-E1. Engine NMS radius is `1.0 × estimated_radius`

**GIVEN** the engine's peak detection step in `image_processing.rs`,
**WHEN** Non-Maximum Suppression (NMS) is applied to distance-transform peaks,
**THEN** the minimum separation between accepted peaks MUST be `1.0 × estimated_radius`
(was `2.0 × estimated_radius`),
**AND** this change applies to all batch analysis calls — both autocalibrate and manual dpo paths,
**AND** re-running a prior batch with this engine version MAY produce slightly different Df values
compared to the prior run; this is expected and documented (more accurate peak resolution).

#### Scenario E1.1 — Adjacent touching-sphere peaks are resolved

- GIVEN a synthetic projection of a dense aggregate where primary center-to-center distance ≈ 1.9 × radius
- WHEN the engine runs NMS with radius 1.0
- THEN both adjacent peaks are accepted (separation 1.9 × radius > NMS threshold 1.0 × radius)
- AND the estimated dpo reflects individual primaries, not fused clusters

#### Scenario E1.2 — NMS still suppresses true noise peaks

- GIVEN a projection with spurious sub-radius noise peaks within 0.5 × estimated_radius of a true peak
- WHEN NMS with radius 1.0 runs
- THEN spurious peaks within 1.0 × radius of any accepted peak are suppressed
- AND the accepted peak count does not include noise-only entries

#### Scenario E1.3 — Re-run of prior batch produces different (more accurate) Df

- GIVEN a prior batch produced `dpo_used = 54.6nm` with the old engine (NMS 2.0)
- WHEN the same images are re-analyzed with NMS 1.0
- THEN `dpo_used` converges closer to the true dpo; Df is no longer systematically saturated at ~2.0
- AND the result difference is not treated as an error — it is expected behavior

### Requirement: R-DELTA-E2. Primary radius estimated as median of ALL detected peaks

**GIVEN** the engine's radius estimation step after NMS yields a set of accepted peaks,
**WHEN** the primary radius (and hence `dpo_nm`) is computed,
**THEN** the radius MUST be the median distance value over ALL accepted peaks (no percentile selection),
**AND** this replaces the prior top-30% selection: no peaks are excluded from the median computation
on the basis of their distance rank,
**AND** when the accepted peak count is 1, the median is that single peak's distance value (no error),
**AND** when the accepted peak count is 0, the autocalibrate call MUST return an error (unchanged
from prior behavior).

#### Scenario E2.1 — All-peaks median with symmetric distribution

- GIVEN NMS yields 20 accepted peaks with distance values forming a roughly symmetric distribution around 10px
- WHEN the radius is estimated
- THEN the result is the median of all 20 values ≈ 10px
- AND no top-N filter is applied before the median

#### Scenario E2.2 — All-peaks median reduces upward bias vs top-30%

- GIVEN NMS yields 10 accepted peaks sorted descending: [14, 13, 12, 11, 10, 9, 8, 7, 6, 5]px
- WHEN the radius is estimated using all-peaks median
- THEN result = 9.5px (median of all 10 values)
- AND the top-30% result would have been median([14, 13, 12]) = 13px — 37% higher

#### Scenario E2.3 — Single accepted peak

- GIVEN NMS accepts exactly 1 peak with distance 10px
- WHEN the radius is estimated
- THEN result = 10px; no error

#### Scenario E2.4 — Zero accepted peaks

- GIVEN NMS accepts 0 peaks (completely empty or uniform image)
- WHEN the radius estimation is called
- THEN the autocalibrate call for that image returns an error; under R3 per-image calibration the batch continues and that image falls back to `dpo_hint` (captured as that image's per-image error when no valid hint exists — no batch-level retry on any other image)

### Requirement: R-DELTA-E3. Autocalibrate default for batch-from-simulation is OFF

**GIVEN** a batch upload request where the frontend explicitly indicates the batch originates
from a simulation (i.e., the request includes `origin: "simulation"` AND `sim_dpo_nm: <positive float>`),
**WHEN** the batch endpoint processes the calibration mode,
**THEN** the effective autocalibrate mode MUST default to `OFF` — the engine does NOT call
`estimate_particles_and_dpo` on any image for the initial dpo estimation,
**AND** the `sim_dpo_nm` value MUST be used as the manual dpo for all images in the batch,
**AND** the user MAY override this default by explicitly passing `autocalibrate_dpo: true` in the
request body — in which case autocalibrate runs per R3 of the main spec,
**AND** for all other batch origins (external ZIP uploads without `origin: "simulation"`),
the default remains `autocalibrate=ON` (unchanged),
**AND** `calibration_source: "manual"` MUST be reported in the response when the sim dpo default is used.

#### Scenario E3.1 — Batch from simulation: sim dpo used by default

- GIVEN a request with `origin: "simulation"`, `sim_dpo_nm: 25.0`
- WHEN the batch endpoint processes the request (no `autocalibrate_dpo` field supplied)
- THEN all images are analyzed with `dpo = 25.0nm`
- AND `calibration_source = "manual"` in the response
- AND `estimate_particles_and_dpo` is NOT called for any image

#### Scenario E3.2 — Sim batch with explicit autocalibrate override

- GIVEN a request with `origin: "simulation"`, `sim_dpo_nm: 25.0`, `autocalibrate_dpo: true`
- WHEN the batch endpoint processes the request
- THEN autocalibrate runs per R3 (per-image calibration; each image resolves its own dpo, `dpo_hint` fallback per image)
- AND `calibration_source = "autocalibrate"` in the response

#### Scenario E3.3 — External ZIP upload: autocalibrate default unchanged

- GIVEN a request without `origin: "simulation"` (e.g., `origin: "external_zip"` or field absent)
- WHEN the batch endpoint processes the request without explicit calibration flags
- THEN the prior default applies: `autocalibrate_dpo: true` if no scale supplied (R2 of main spec)
- AND `sim_dpo_nm` field is ignored if present

#### Scenario E3.4 — Missing sim_dpo_nm with simulation origin

- GIVEN a request with `origin: "simulation"` but `sim_dpo_nm` absent or non-positive
- WHEN the batch endpoint validates the request
- THEN HTTP 400 with error indicating `sim_dpo_nm` is required for simulation-origin batches

#### Scenario E3.5 — Sim default visually surfaced by frontend (contract anchor)

- GIVEN the frontend submits a sim-origin batch without explicit autocalibrate
- WHEN the response returns with `calibration_source = "manual"` and `calibration_used.dpo_nm = sim_dpo_nm`
- THEN the frontend displays: "Using known dpo = {sim_dpo_nm} nm from simulation. Override?"
- AND the toggle to enable autocalibrate is visible and functional

### Requirement: R-DELTA-E4. Detector validation: synthetic geometry within ±10% of true dpo

**GIVEN** a synthetic projection generated from a known geometry (dpo=25nm, scale=80px/100nm,
implying true primary radius = `25/2 × 80/100 = 10px`),
**WHEN** `estimate_particles_and_dpo` is called on this projection,
**THEN** the returned `dpo_nm` MUST be within ±10% of the true dpo (i.e., 22.5nm ≤ result ≤ 27.5nm),
**AND** this property is enforced by an integration test in `aglogen_core/engine/tests/`
that generates the synthetic projection programmatically and asserts the ±10% bound,
**AND** this test MUST pass in CI (`cargo test`) to validate the combined effect of:
NMS radius 1.0, all-peaks median, and scientific PNG (binary-thresholded) input.

#### Scenario E4.1 — Synthetic geometry: dpo within tolerance

- GIVEN a programmatically generated binary image with exactly 10px-radius circles at known positions
- WHEN `estimate_particles_and_dpo` runs on this image with scale=80px/100nm
- THEN returned `dpo_nm` ∈ [22.5, 27.5] (±10% of 25nm)

#### Scenario E4.2 — Detector rejects degenerate synthetic input

- GIVEN a blank (all-white) synthetic image fed to `estimate_particles_and_dpo`
- WHEN the function runs
- THEN it returns an error (0 peaks detected); does not return a value outside the valid range

#### Scenario E4.3 — Tolerance holds across varying particle counts

- GIVEN synthetic projections with N=10, N=50, N=100 circles of 10px radius (all same dpo)
- WHEN `estimate_particles_and_dpo` runs on each
- THEN all three results satisfy dpo_nm ∈ [22.5, 27.5]

---

### Requirement: R-DELTA-I. Simulation detail page exposes "Analyze projections" entry point

**GIVEN** a simulation detail page at `/projects/{projectId}/simulations/{simId}/`,
**WHEN** the simulation has completed,
**THEN** the page MUST render an "Analyze projections" button,
**AND** `{simId}` MUST be the UUID of the current simulation,
**AND** the panel's analysis action is only offered when the simulation has stored geometry (the projections render from it; the endpoint refuses otherwise — R-DELTA-K),
**AND** clicking the button MUST open the direct-analysis panel on the same page (a client-side toggle with `aria-expanded`, no route transition),
**AND** the panel MUST offer the same options the projection export offers — `grid` (az/el step, defaults 30°/30°) or `fibonacci` (n, default 50), `img_size` (default 512) and `algorithm` (default `granulated_2012`) —
**AND** launching from the panel MUST submit to the single-simulation endpoint (R-DELTA-K), poll the job's per-view progress and link each created batch at `/projects/{projectId}/fraktal/batch/{batchId}`,
**AND** the ZIP upload flow MUST remain unchanged on its own page (for external images and photographs): the button no longer navigates there.

#### Scenario I.1 — Happy path: button navigates with correct params

- GIVEN a completed simulation with `sim_id = "abc-123"`
- WHEN the user clicks "Analyze projections"
- THEN the panel opens on the simulation page scoped to exactly that simulation: `projectId` and `abc-123` (the UUID of the current simulation — the "correct params" of the title)
- AND no route transition occurs (the historical title is kept verbatim per the archive rule; the "navigation" it names is the panel opening, not a route change)

#### Scenario I.2 — Button absent when simulation not yet complete

- GIVEN a simulation whose status is "running" or "pending"
- WHEN the simulation detail page renders
- THEN the "Analyze projections" button is NOT shown
- AND no analysis panel is offered

#### Scenario I.3 — Button present for completed simulation

- GIVEN a simulation with status "completed"
- WHEN the simulation detail page renders
- THEN the "Analyze projections" button IS visible and carries `aria-expanded` reflecting the panel state

#### Scenario I.4 — Panel launches the direct job and shows per-view progress

- GIVEN the panel open on a completed simulation
- WHEN the user launches the analysis
- THEN the request goes to the R-DELTA-K endpoint and the panel shows "Analyzing view {current} of {total}" while the job runs
- AND on success the panel links the created batch at `/projects/{projectId}/fraktal/batch/{batchId}`

#### Scenario I.5 — Errors surface in the panel

- GIVEN the panel open
- WHEN the request fails (guard, network or job error)
- THEN the panel shows the error message and the button becomes usable again
- AND no navigation to the batch upload page occurs

---

### Requirement: R-DELTA-J. Batch upload page propagates origin and sim_id query params to component

**GIVEN** the batch upload page at `/projects/{id}/fraktal/batch/upload`,
**WHEN** it is loaded with query params `?origin=simulation&sim_id={X}`,
**THEN** the page MUST parse both `origin` and `sim_id` from the URL query string,
**AND** pass them as props to the `FraktalBatchUpload` component:
`origin: string | null` and `sim_id: string | null`,
**AND** when `origin = "simulation"` AND `sim_id` is a valid non-empty string, the
`FraktalBatchUpload` component MUST operate in simulation-origin mode (pre-fill from sim),
**AND** when `origin` is absent, or `sim_id` is absent or empty, the component MUST
operate in standard external-upload mode (no pre-fill) without error,
**AND** when query params are malformed (e.g., `sim_id=` empty string, unexpected chars),
the component MUST fall back to external mode and MUST NOT throw or show an error page.

#### Scenario J.1 — Both params present: simulation-origin mode activated

- GIVEN navigation to `…/upload?origin=simulation&sim_id=abc-123`
- WHEN the page mounts and parses query params
- THEN `FraktalBatchUpload` receives `origin="simulation"` and `sim_id="abc-123"` as props
- AND the component enters simulation-origin mode

#### Scenario J.2 — Missing sim_id: falls back to external mode

- GIVEN navigation to `…/upload?origin=simulation` (no `sim_id` param)
- WHEN the page mounts
- THEN `FraktalBatchUpload` receives `origin="simulation"` and `sim_id=null`
- AND the component falls back to standard external-upload mode
- AND no error or warning is shown to the user

#### Scenario J.3 — No query params: standard external mode

- GIVEN navigation to `…/upload` (no query params)
- WHEN the page mounts
- THEN `FraktalBatchUpload` receives `origin=null` and `sim_id=null`
- AND the component renders in the standard external-upload mode unchanged

#### Scenario J.4 — Malformed query param: safe fallback

- GIVEN navigation to `…/upload?origin=simulation&sim_id=` (empty sim_id)
- WHEN the page parses the query string
- THEN `sim_id` is treated as null/empty
- AND the component falls back to external mode
- AND the page does NOT throw, does NOT show an error boundary

#### Scenario J.5 — Unknown origin value: ignored, external mode

- GIVEN navigation to `…/upload?origin=unknown_value&sim_id=abc-123`
- WHEN the page passes props to `FraktalBatchUpload`
- THEN the component does not recognize `origin="unknown_value"` as simulation-origin
- AND operates in external mode (sim_id is ignored when origin is not "simulation")

<!-- Last sync: 2026-05-06 from change fraktal-bisection-ux -->

---

### Requirement: R12. Batch-vs-linked-simulation comparison (C1)

A batch links **at most one** simulation (`FraktalBatch.sim_id`, `models.py:307`). The summary
payload SHALL gain an additive `study_comparison` block, built by ONE shared pure function
`_build_study_comparison(sim_id, image_rows)` (r2 MAJOR: builder 1 runs BEFORE the batch row
exists — `views.py:666→672`, `tasks.py:718→740` — so the helper takes primitives, not a
`FraktalBatch` instance) consumed by ALL THREE payload builders (`_build_batch_response`
`views.py:531` with `images_out`, `_serialize_batch_from_db` `views.py:840`, inline
`batch_detail_view` `views.py:1083-1095`):

```json
{
  "sim_id": "…uuid or null…",
  "images_with_df": 30,
  "images_without_df": 2,
  "image_df": {"n": 30, "mean": …, "median": …, "min": …, "max": …, "n_converged": 26, "n_approximate": 4},
  "sim_df": {"value": 2.42, "target_df": 2.30},
  "mean_delta": 0.11,
  "deltas": [0.05, -0.12, …],
  "show_sorensen_note": true
}
```

- **Population (r2 BLOCKER-1):** a value for image Df is `fractal_dimension` when
  `quality == "converged"` and `df_estimate` when `quality == "approximate"` (canonical R7
  / `fraktal-batch-contract.md:200,240` precedent; approximate rows carry
  `fractal_dimension = null` when `quality == "approximate"` — canonical
  `fraktal-batch-contract.md:178`, R6.3; query at `views.py:875-884`). `images_with_df` = count of contributing
  values; `n_converged`/`n_approximate` = per-quality breakdown of contributors.
- `sim_df.value` = `metrics["fractal_dimension"]` of the sim (`views.py:1132`); the `0.0`
  sentinel counts as MISSING (r1 m4). `target_df` = the sim's target Df when available
  (`sim.parameters`), else `null`.
- `deltas` = per-image `value − sim_df.value` (contributors only); `mean_delta` = mean of
  `deltas`, `null` when empty. NO tolerance percentage (Fase 0: no evidenced 2D-vs-3D tolerance).
- `show_sorensen_note: true` (renamed from `sorensen_note` — r1 M5 collision with the R11
  string key) signals the UI to render the canonical R11 note at batch level.
- NO `per_config` (r1 B1/M2 — one sim per batch; multi-config comparison lives in the
  Change A study tab, R5/R7 of `batch-box-counting`).

#### Scenario R12.1 — Block present

- **GIVEN** a batch linked to a sim (`fractal_dimension = 2.42`) with 26 converged images
  (carrying `fractal_dimension`) and 4 approximate images (carrying `df_estimate`)
- **AND** `images_without_df = total_images − images_with_df` and `image_df.n == images_with_df`
  (r3 minor 12 — both keys defined, no silent duplication)
- **WHEN** any of the three builders serializes the batch
- **THEN** `images_with_df: 30`, `image_df.n_converged: 26, n_approximate: 4`, the stats
  computed over the 30 contributing values (26 `fractal_dimension` + 4 `df_estimate`), and
  ALL THREE builders emit IDENTICAL `study_comparison` content
- **AND** every pre-existing summary key is unchanged

#### Scenario R12.2 — No sim, no metric, or empty

- **GIVEN** a batch without `sim_id`, whose sim row was deleted, whose sim lacks
  `fractal_dimension` (or carries the 0.0 sentinel), or with zero contributing image values
- **WHEN** the summary is serialized
- **THEN** `study_comparison` is `null` (deleted-sim case mirrors `build_comparison_data`'s
  `DoesNotExist` handling, `services/batch.py:264`, function starting ~:239 — r3 minor 9)

#### Scenario R12.3 — Exactly one comparison card and one Sorensen note (r4 MAJOR-3)

- **GIVEN** the SummaryPage today renders `FraktalComparisonCard` (canonical R9/R11 card, with
  `sim_box_counting_df` and the Sorensen note) — note: `build_comparison_data` does NOT apply
  the 0.0-sentinel rule, so the same sim could render `0.0` there and `null` here
- **WHEN** this change ships
- **THEN** `BatchStudyComparisonCard` REPLACES `FraktalComparisonCard` at its SWAP POINT —
  `FraktalBatchResultsView.tsx:279` (the shared component mounted by BOTH the SummaryPage
  `FraktalBatchSummaryPage.tsx:120` AND the live page `app/projects/[id]/fraktal/batch/page.tsx:150`;
  r5 minor 2: both pages swap, no prop fork). It renders when `study_comparison` is non-null
  (applying the sentinel rule) and the legacy card does not render alongside it
- **AND** the canonical R11 Sorensen note is rendered EXACTLY ONCE per page (by the new card,
  when `show_sorensen_note`)
- **AND** the legacy `comparison` block stays UNCHANGED (canonical R9/R11, no sentinel rule)
  but is NOT a marker source — `study_comparison.sim_df.value` is the only permitted source
  for the marker and the new card (r5 nit 8)
- **AND** the null branch is pinned (r6 MINOR-1): when `study_comparison` is `null` — the real
  case where a sim IS linked but its metric is missing/`0.0`/deleted, since
  `build_comparison_data` renders the legacy card whenever `sim_id` is non-null
  (`services/batch.py:255-270`) — the SummaryPage shows **NO comparison card and NO legacy
  fallback** — as a legacy fallback would reintroduce the `0.0` rendering D4 exists to fix); the
  sim/target info is simply absent, and a test MUST distinguish this case from the non-null
  one

### Requirement: R13. In-place bulk re-analysis of failed images (C3)

Project-nested action `POST projects/<project_pk>/fraktal/batches/<pk>/reanalyze-failed/`
(r1 m1) with an **enforceable** permission check (r2 MAJOR): `IsProjectOwnerOrShared` only
implements `has_object_permission` only (`apps/accounts/permissions.py:8-41`; the class does
NOT implement `has_permission` — r4 minor 8) and this family uses
function views with `IsAuthenticated` only — the view SHALL fetch the `Project` by
`project_pk` and call `IsProjectOwnerOrShared().has_object_permission(request, None, project)`
explicitly; a non-shared authenticated user gets **403**.

Behavior — only images with `quality: "failed"` are re-analyzed, **in place by UPDATE** (r2
minor — replaces the delete/reinsert wording; avoids `unique_together` churn entirely):

- Each failed `FraktalBatchImage` row is UPDATED by pk with the new analysis result fields
  (`fractal_dimension`, `prefactor`, `r_squared`, `n_particles_counted`, `dpo_used`, `error`,
  `rg_nm`, `quality`, `df_estimate`, `bisection_iterations`, `bisection_residual`,
  `failure_reason`, and the new nullable `pixels_per_100nm` per the persistence delta — r3
  MAJOR 3: the four diagnostic fields MUST be updated or a re-analyzed approximate image
  would feed a STALE `df_estimate` into `mean_df_inclusive` and drill-down diagnostics).
- **Preserved unchanged (r2 minor):** `png_bytes`, `png_scientific_bytes` (no
  re-rasterization — the PNG endpoint serves `Cache-Control: immutable` and canonical
  persistence requires hash-equal bytes), `analysis_input_variant` (reused as-is),
  `filename`, `azimuth`, `elevation`, `index`. Analysis inputs: `dpo = batch.dpo_used`,
  `autocalibrate_dpo = false`.
- **Aggregate recompute (r1 MAJOR / r2-r4 corrections):** after the row updates, batch aggregates are
  recomputed over the FULL row set. Persisted columns — EXACTLY the 7 `persist_batch_results`
  writes (`n_images`, `n_successful`, `mean_df`, `std_df`, `median_df`, `min_df`, `max_df`;
  `services/batch.py:519-520,537-546`).
- **READ-DERIVED stats (AMENDED by fix round 2, fresh-pass JD-A-002/JD-A-003):** `q1_df`/`q3_df`
  and `mean_df_inclusive` are NOT model columns (canonical persistence R8 lists them but the
  model never had them — pre-existing canonical/code gap, out of scope). They are computed at
  READ time by ALL THREE payload builders with the SAME `np.percentile(arr, 25/75)` population
  (`compute_batch_statistics`: builder 1 `views.py:584` + `batch.py:293-341,339-340`; builders
  2/3 `views.py:918-919` and `views.py:1079-1096` via `compute_batch_statistics(images_data)`) —
  payload parity across builders so the Q1/Q3 stat cards do NOT flap between the sync
  re-analysis response and the next page load (the defect the fix round closed). The
  re-analysis SERVICE does not persist them as columns (they are read-derived), and does not
  compute them at all — it only writes the 7 persisted columns.
- **SCOPING (r7/r2-amended):** the canonical R7/R8 quartile coverage gap (canonical contract R7
  and persistence R8 list `q1_df`/`q3_df` as fields though the model has no such columns) is
  PRE-EXISTING and not addressed by this change; the builder parity above ALIGNS the payloads
  with canonical R8's field list as closely as the schema allows.
  Populations: canonical R7 (`mean_df` converged-only over `fractal_dimension`,
  `mean_df_inclusive` inclusive incl. `df_estimate`), `ddof=0`; `n_successful` = non-null
  `fractal_dimension` count (the `persist_batch_results` semantics — the Df histogram's own
  `n_successful`, converged+approximate per the distributions spec, is a DIFFERENT quantity
  and is not touched by this recompute — r4 minor 9). The subset MUST NOT be passed to
  `persist_batch_results` as-is (the real hazard: `batch.n_images = len(image_results)`,
  `services/batch.py:519`); either a `rows_scope="full"` mode or an explicit full-set
  recompute in the new service — implementer's choice, contract pins the observable outcome
  (no `min_df > mean_df`-class incoherence in the same payload).
- **Boundary:** ≤30 failed images → sync, response `200` with the updated batch summary
  payload (including `study_comparison`); >30 → async via a thin Celery wrapper, response
  `202 {job_id, status: "queued"}` (canonical shape, r1 B4; `fraktal_status_view` reusable
  if the wrapper reports `{"batch_id": …}` as `tasks.py:775-777` does).
- **Errors:** zero failed images → `400 {"detail": …, "code": "no_failed_images"}` (r2 minor:
  body shape pinned to the sibling `{"detail": …}` convention, `views.py:1246-1249`). Any
  other failure → the canonical `failed` job payload (async) or a 500 (sync).
- **Calibration (r1 M6 / r2 minor):** the new nullable per-image `pixels_per_100nm` (see the
  persistence delta) is used when present, else the batch scale; batch-level
  `calibration_source` is LEFT UNCHANGED — per-image provenance is observable ONLY through
  the new nullable field.

#### Scenario R13.1 — Async bulk re-analysis stays in place

- **GIVEN** a batch with 45 failed images
- **WHEN** the action is called by a shared project user
- **THEN** the response is `202 {job_id, status: "queued"}`; on completion the SAME batch
  holds updated rows (same pks, PNG bytes hash-equal), `n_images` unchanged, aggregates
  recomputed over the full set with R7 populations, and the failed set shrinks to
  still-failing images

#### Scenario R13.2 — Sync and empty cases

- **GIVEN** 12 failed images → `200` with the updated summary payload
- **GIVEN** 0 failed images → `400 {"detail": …, "code": "no_failed_images"}`
- **GIVEN** an authenticated user without project access → `403`

### Requirement: R-DELTA-S. Direct simulation FRAKTAL analysis (server-side projections)

**GIVEN** a project with a study whose simulations are completed and carry geometry,
**WHEN** the authenticated owner POSTs `simulation_ids`, `mode` (`grid` | `fibonacci`), `config` (`img_size`, plus `az_step`/`el_step` for grid or `n` for fibonacci) and optionally `algorithm` to `/api/v1/projects/{project_pk}/studies/{study_pk}/fraktal/analyze-simulations/`,
**THEN** the endpoint MUST return 202 with `{job_id, status: "queued", total_sims, total_images}` and enqueue one async job,
**AND** MUST return 400 for an empty `simulation_ids`, simulations outside the study, simulations not completed or without geometry, an invalid mode/config, more than 50 simulations, or more than 2000 total projections,
**AND** the job MUST render each simulation's projections server-side with the same pipeline as the study export (`render_projection_dual_png`, directions from `_compute_directions`, per-image `pixels_per_100nm = 100 * img_size / (max(bbox_w, bbox_h) * 1.04 * scale_factor_nm)` with `get_scale_factor_nm`),
**AND** the job MUST analyze those images through the same batch path as a ZIP upload (`analyze_fraktal_batch_per_image_scale` + `persist_batch_results`, scientific PNG as engine input when present),
**AND** MUST create ONE `FraktalBatch` per simulation with `origin="simulation"`, `sim_id` set, and `dpo_used` resolved from `sim_dpo_nm = get_primary_particle_diameter_nm(parameters)` with auto-calibration OFF,
**AND** MUST report per-simulation progress and isolate per-simulation failures in `failed_sims` without aborting the remaining simulations,
**AND** the created batches MUST be readable through the existing batch views (drill-down, PNG, CSV, distributions) unchanged.

#### Scenario: Happy path — two simulations, one batch each

- GIVEN two completed simulations with geometry in the study
- WHEN POST with `{simulation_ids: [a, b], mode: "fibonacci", config: {n: 4, img_size: 64}}`
- THEN 202 with `total_sims: 2`, `total_images: 8`
- AND the job creates two `FraktalBatch` rows, one per simulation, both `origin="simulation"` with their `sim_id`, each with 4 `FraktalBatchImage` rows carrying positive `pixels_per_100nm`

#### Scenario: Foreign simulation rejected

- WHEN POST includes a simulation that does not belong to the study
- THEN 400 with `Some simulation_ids do not belong to study <study_pk>`

#### Scenario: Size caps

- WHEN POST lists more than 50 simulations, or the requested views exceed 2000 total images
- THEN 400 with an explicit cap message

#### Scenario: Partial failure isolation

- GIVEN two simulations where one has unreadable geometry
- WHEN the job runs
- THEN the readable simulation still produces its batch and the failing one appears in `failed_sims`

#### Scenario: Unauthenticated

- WHEN POST without auth
- THEN 401/403

### Requirement: R-DELTA-K. Direct single-simulation FRAKTAL analysis (server-side projections, no study)

The API MUST provide `POST /api/v1/projects/{project_pk}/simulations/{sim_pk}/fraktal/analyze-projections/` accepting `{mode, config, algorithm}` with the same options the export panel offers (`grid` with `az_step`/`el_step`, `fibonacci` with `n`, plus `img_size`; defaults 30°/30°/50/512, `granulated_2012`), validated and counted by the same helpers as the #456 study flow, and returning `202 {job_id, status: "queued", total_views}`.

The enqueued task MUST render the projections of that ONE simulation server-side with the export pipeline (`render_projection_dual_png`, same per-image scale rule), and create exactly one `FraktalBatch` through the study-agnostic single-simulation path with `origin="simulation"`, `sim_id` = the simulation's UUID and `sim_dpo_nm = get_primary_particle_diameter_nm(params)` — the scalar `primary_particle_diameter_nm` key, where the application mirrors the #460 distribution center for polydisperse runs (falling back to legacy radius × 2, then a 50 nm default) — with autocalibrate OFF (R-DELTA-E3 semantics).

The task MUST report per-view PROGRESS states in the #456 shape (`{stage: "analyzing", current, total, progress}`) driven by an optional additive progress callback on the render service (the #456 study flow is unchanged), reaching `progress = 1.0` on success.

The endpoint MUST refuse before enqueueing: `404` when the project is unknown to the requester or the simulation does not exist in that project, `400` when the simulation is not completed or has no geometry, when `mode`/`config`/`algorithm` are invalid, or when the view count exceeds the 2000 cap (R5 adapted to one simulation). A broker outage MUST mirror #456: `503` above the 30-view inline limit, a synchronous run returning the same outcome shape below it.

#### Scenario: K.1 — 202 contract with the total view count

- GIVEN a completed simulation with geometry in project `P`, owned by the requester
- WHEN `POST .../simulations/{sim_pk}/fraktal/analyze-projections/` runs with `{"mode": "fibonacci", "config": {"n": 4, "img_size": 64}, "algorithm": "voxel_2018"}`
- THEN the response is `202` with `job_id`, `status: "queued"` and `total_views: 4`
- AND the task is enqueued with exactly those parameters plus the project and user ids

#### Scenario: K.2 — Guards refuse before any work

- WHEN the same request names a simulation of another project, a project the requester does not own (404), a not-completed simulation or one without geometry (400)
- THEN the guard fires before the task is enqueued and no `FraktalBatch` is created

#### Scenario: K.3 — View-count cap

- GIVEN a grid config spanning more than 2000 views (e.g. az/el step 1°/1°)
- WHEN the request runs
- THEN the response is `400` naming the cap and nothing is enqueued

#### Scenario: K.4 — Per-view progress reaching one

- GIVEN the single-simulation task running with a job id
- WHEN the render loop completes views
- THEN each PROGRESS state carries `{stage: "analyzing", current, total, progress}` with `current` advancing per view
- AND the final `progress: 1.0` state is emitted only once the `FraktalBatch` has been created — never at render completion, which precedes the analysis phase

#### Scenario: K.5 — The batch carries the simulation origin and polydisperse dpo

- GIVEN a completed polydisperse simulation whose parameters carry `primary_particle_diameter_nm: 42.0` as the #460 distribution center
- WHEN the task succeeds
- THEN exactly one `FraktalBatch` exists with `origin: "simulation"`, `sim_id` = the simulation's UUID, `calibration_source: "manual"` and `dpo_used: 42.0`

#### Scenario: K.6 — Broker outage mirrors the study flow

- GIVEN the Celery broker unavailable
- WHEN the request exceeds the 30-view inline limit
- THEN the response is `503` with a retryable message and no batch is created
- WHEN instead the request is within the inline limit
- THEN it runs synchronously and returns the same outcome shape as the polled path
