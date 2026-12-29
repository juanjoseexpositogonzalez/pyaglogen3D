# Delta: fraktal-batch-persistence

## MODIFIED Requirements

### Requirement: R2. FraktalBatchImage rows store per-image data + PNG bytes

**GIVEN** N images in a batch,
**WHEN** the batch task completes,
**THEN** N `FraktalBatchImage` rows exist, each with: `batch` (FK), `index` (int, unique together with `batch`), `filename`, `azimuth`, `elevation`, `fractal_dimension`, `prefactor`, `r_squared`, `n_particles_counted`, `dpo_used`, `error`, `png_bytes` (`BinaryField`), `png_scientific_bytes` (`BinaryField`, nullable), `rg_nm` (`FloatField`, nullable), `analysis_input_variant` (string, NOT NULL), `npo_corrected` (`FloatField`, nullable — #449),
**AND** when the batch ZIP contains a scientific PNG for a direction, `png_scientific_bytes` MUST be populated with the threshold-applied binary bytes (post-render: pixels > 127 → 255, pixels ≤ 127 → 0; output is EXACTLY 0 or 255 per pixel — no tolerance),
**AND** when the batch ZIP does NOT contain a scientific PNG for a direction (legacy batch), `png_scientific_bytes` MUST be NULL (not empty bytes — NULL),
**AND** `analysis_input_variant` MUST be set to `"scientific"` when `png_scientific_bytes` was fed to the FRAKTAL engine for this image, and `"presentation"` when `png_bytes` was used instead,
**AND** `rg_nm` MUST be populated from the engine result when the analyzer returns a valid radius of gyration for that image,
**AND** `rg_nm` MUST be stored as NULL when the analyzer does not produce an Rg value for that image (analysis failure, or engine version that does not output Rg),
**AND** `npo_corrected` (#449) MUST be populated from the engine result when the analysis is a successful granulated-2012 run whose features fall inside the calibration domain, and MUST be NULL otherwise (voxel-2018, failed images, out-of-domain) — the raw `n_particles_counted` column keeps its exact semantics and is stored unchanged alongside,
**AND** existing rows written before this migration have `rg_nm = NULL` and MUST remain fully accessible without error (additive field, no destructive migration),
**AND** existing rows written before migration `0008` have `analysis_input_variant = "presentation"` as the migration default and MUST remain fully accessible without error (additive field),
**AND** each row MUST additionally contain:
- `quality: CharField max_length=12, default="converged"` —
  choices: `converged | approximate | excluded | failed`
- `bisection_iterations: IntegerField, null=True`
- `bisection_residual: FloatField, null=True`
- `failure_reason: CharField max_length=20, null=True` —
  choices: `no_sign_change | kf_negative | iteration_limit | none | null`
- `df_estimate: FloatField, null=True`
- `pixels_per_100nm: FloatField, null=True, blank=True` — per-image calibration scale in
  pixels per 100 nm; populated at analysis time from `directions[i].pixels_per_100nm` when
  the corresponding ZIP `directions[]` entry carries it, and from the batch-level broadcast
  value when it does not (same two sources as the calibration semantics of
  `fraktal-batch-contract.md` R1)
**AND** existing rows written before migration `0011` have `quality = "converged"` (column
default) and all four new nullable fields as NULL; they MUST remain fully accessible
without error.

**AND** the bulk re-analysis defined in R13 (capability `fraktal-batch-contract`, change
`fraktal-batch-extensions`) uses the persisted per-image `pixels_per_100nm` value when
present and falls back to the batch scale when NULL, leaving the batch-level
`calibration_source` unchanged (per-image provenance is observable through this field only),
**AND** rows written before this migration have `pixels_per_100nm = NULL` and keep it (no
backfill) — their re-analysis (R13) falls back to the batch scale,
**AND** rows written before this migration (#449) have `npo_corrected = NULL` and keep it
(no backfill); they MUST remain fully accessible without error (additive field).

(Previously: R2 did not include `quality`, `bisection_iterations`, `bisection_residual`,
`failure_reason`, `df_estimate`, `analysis_input_variant`, `rg_nm`, `pixels_per_100nm` or `npo_corrected`; which PNG variant was
fed to the analyzer was not recorded anywhere, and per-image Rg values and bisection diagnostic
data were not persisted.)

#### Scenario 2.1 — Converged image persistence

- GIVEN an image whose bisection converged (residual 0.04, iterations 12, Df 1.82)
- WHEN the batch task stores the result
- THEN the row has `quality = "converged"`, `bisection_iterations = 12`,
  `bisection_residual = 0.04`, `failure_reason = "none"`, `df_estimate = 1.82`,
  `fractal_dimension = 1.82`

#### Scenario 2.2 — Approximate image persistence

- GIVEN an image where bisection reached iteration limit with residual 0.5 (< 1.0 threshold)
- WHEN the batch task stores the result
- THEN `quality = "approximate"`, `bisection_residual = 0.5`, `failure_reason = "iteration_limit"`,
  `df_estimate` is set to the best Df approximation, `fractal_dimension = null`

#### Scenario 2.3 — Excluded image persistence (no_sign_change)

- GIVEN an image where bisection reported no_sign_change failure
- WHEN the batch task stores the result
- THEN `quality = "excluded"`, `failure_reason = "no_sign_change"`,
  `df_estimate = null`, `bisection_residual = null`, `fractal_dimension = null`

#### Scenario 2.4 — Failed image persistence (kf_negative)

- GIVEN an image where bisection reported kf_negative failure
- WHEN the batch task stores the result
- THEN `quality = "failed"`, `failure_reason = "kf_negative"`,
  `df_estimate = null`, `fractal_dimension = null`

#### Scenario 2.5 — Engine crash persistence

- GIVEN an image where the engine crashed without surfacing a bisection category
- WHEN the batch task stores the result (catching the exception)
- THEN `quality = "failed"`, `failure_reason = null` (not "none"),
  `df_estimate = null`, `bisection_iterations = null`, `bisection_residual = null`

#### Scenario 2.6 — Legacy row backward compatibility

- GIVEN a `FraktalBatchImage` row created before migration `0011`
- WHEN the drill-down or list endpoint is queried for this row
- THEN HTTP 200; `quality = "converged"` (column default); all four new nullable fields are null
- AND `fractal_dimension` and all other pre-migration fields serve correctly without error

#### Scenario 2.7 — New batch: scientific bytes used → variant recorded

- GIVEN a new-mode ZIP where direction `i` has both presentation and scientific PNGs
- WHEN the batch task completes (sync or async)
- THEN the `FraktalBatchImage` row for direction `i` has `png_scientific_bytes` non-NULL
- AND `analysis_input_variant = "scientific"`

#### Scenario 2.8 — Legacy batch: presentation used → variant recorded

- GIVEN a legacy ZIP with no `*.scientific.png` files
- WHEN the batch task completes
- THEN every `FraktalBatchImage` row has `png_scientific_bytes = NULL`
- AND `analysis_input_variant = "presentation"`

#### Scenario 2.9 — Pre-migration rows: default variant applied

- GIVEN existing `FraktalBatchImage` rows written before migration `0008`
- WHEN the drill-down endpoint is queried for any of these rows
- THEN HTTP 200 is returned; `analysis_input_variant = "presentation"` (migration default)
- AND `png_bytes` serves correctly; no error

#### Scenario 2.10 — Index uniqueness unchanged

- GIVEN a new-mode batch
- WHEN two rows with the same `(batch, index)` are attempted
- THEN the unique constraint is violated; second insert is rejected (unchanged behavior)

#### Scenario 2.11 — Re-analysis uses persisted per-image scale

- GIVEN a failed image whose row carries `pixels_per_100nm = 4.2` (populated at first analysis)
- WHEN the bulk re-analysis of R13 processes that image
- THEN the analysis runs at scale 4.2 pixels per 100 nm (not the batch broadcast value)
- AND the batch-level `calibration_source` is unchanged after the re-analysis

#### Scenario 2.12 — Mixed population at first analysis (r4 minor 6)

- GIVEN a grid-mode ZIP where direction `i` carries `directions[i].pixels_per_100nm = 4.2`
  and direction `j` does not (batch-level `parameters.pixels_per_100nm = 3.8`)
- WHEN the batch task stores both rows
- THEN row `i` has `pixels_per_100nm = 4.2` (per-direction source)
- AND row `j` has `pixels_per_100nm = 3.8` (batch broadcast source)

#### Scenario 2.13 — Corrected count persisted additively (#449)

- GIVEN a successful granulated-2012 analysis whose features fall inside the calibration
  domain
- WHEN the batch task stores the result
- THEN the row has `npo_corrected` populated with the corrected count
- AND `n_particles_counted` stores the raw visual count unchanged (both values coexist)

#### Scenario 2.14 — Null correction persisted for non-granulated/failed/legacy (#449)

- GIVEN a voxel-2018 result, a failed analysis, or an out-of-domain granulated-2012 result
- WHEN the batch task stores the result
- THEN the row has `npo_corrected = NULL`
- AND pre-migration rows keep `npo_corrected = NULL` (no backfill) and serve without error

### Requirement: R3. Drill-down endpoint returns single-image detail

**GIVEN** a batch + image index,
**WHEN** `GET /api/v1/projects/{project_pk}/fraktal/batches/{batchId}/images/{index}/`,
**THEN** the response includes the image's metrics (R6 of `fraktal-batch-contract`) plus navigation hints `prev_index` and `next_index` (each may be null at the boundaries),
**AND** the response MUST include `has_scientific_png: bool`,
**AND** `has_scientific_png` is `true` when `png_scientific_bytes IS NOT NULL` for this row,
**AND** `has_scientific_png` is `false` when `png_scientific_bytes IS NULL`,
**AND** `has_scientific_png` MUST always be present in the response (never omitted, even for legacy rows),
**AND** the response MUST include `analysis_input_variant: "presentation" | "scientific"`,
**AND** `analysis_input_variant` MUST always be present (never omitted, never null),
**AND** the response MUST include `rg_nm: float | null`,
**AND** `rg_nm` is the stored value from `FraktalBatchImage.rg_nm` — null for legacy rows or failed images,
**AND** `rg_nm` MUST always be present in the response (never omitted, even for legacy rows),
**AND** the response MUST include `npo_corrected: float | null` (#449) — the stored value from
`FraktalBatchImage.npo_corrected`; null for legacy rows, failed images, voxel-2018 results,
and out-of-domain inputs; always present in the response (never omitted),
**AND** for legacy rows (pre-migration `0008`), `analysis_input_variant` MUST equal `"presentation"`.

(Previously: drill-down response included `has_scientific_png` but not `analysis_input_variant`, `rg_nm`, or `npo_corrected`.
This delta adds the fields to the response.)

#### Scenario 3.1 — New-mode batch: scientific used

- GIVEN `index = 0`, new-mode batch, `png_scientific_bytes` non-NULL
- WHEN drill-down endpoint is called
- THEN HTTP 200; `has_scientific_png = true`; `analysis_input_variant = "scientific"`
- AND `prev_index = null`; `next_index = 1`

#### Scenario 3.2 — Legacy row: presentation variant

- GIVEN a `FraktalBatchImage` row created before migration `0008` (or from a legacy-mode batch)
- WHEN drill-down is called for that row
- THEN HTTP 200; `has_scientific_png = false`; `analysis_input_variant = "presentation"`
- AND no error is raised; navigation unaffected

#### Scenario 3.3 — Mixed batch: variant reflects per-image selection

- GIVEN a batch with N=10 where directions 0-7 have scientific bytes and directions 8-9 do not
- WHEN drill-down is called for index=0 and index=9
- THEN index=0 returns `analysis_input_variant = "scientific"`
- AND index=9 returns `analysis_input_variant = "presentation"`

#### Scenario 3.4 — Out-of-range index

- GIVEN `index = 99`, N = 10
- WHEN drill-down is called
- THEN HTTP 404 (unchanged from R3 of main spec)

#### Scenario 3.5 — Cross-project access

- GIVEN batch belongs to another project
- WHEN drill-down is called
- THEN HTTP 403 (unchanged from R3 of main spec)

#### Scenario 3.6 — Corrected count served with null semantics (#449)

- GIVEN a row with `npo_corrected` populated (in-domain granulated-2012) and a legacy row
  with `npo_corrected = NULL`
- WHEN drill-down is called for both rows
- THEN the first response carries the corrected float and the second carries `null`
- AND `n_particles_counted` is present and unchanged in both
