# Delta: csv-export-locale

## MODIFIED Requirements

### Requirement: R4. Batch CSV endpoint returns N data rows + summary row

**GIVEN** a `FraktalBatch` with N images,
**WHEN** `GET /api/v1/projects/{project_pk}/fraktal/batches/{batchId}/csv/`,
**THEN** the response MUST be HTTP 200, `Content-Type: text/csv`, with: header row + N image rows + 1 blank row + 1 summary row,
**AND** image row columns are: `index, filename, azimuth, elevation, fractal_dimension, prefactor, r_squared, n_particles_counted, error, dpo_used, autocalibrate_source, scale_factor_nm, pixels_per_100nm, quality, bisection_iterations, bisection_residual, failure_reason, df_estimate, npo_corrected`,
**AND** the 5 new columns are appended AFTER `pixels_per_100nm` (end of existing image row set),
**AND** `npo_corrected` (#449) is appended AFTER `df_estimate` (end of the image row set); NULL → empty cell; the raw `n_particles_counted` column is unchanged,
**AND** summary row columns extend with: `n_converged, n_approximate, n_excluded, n_failed, mean_df_inclusive` appended after existing summary fields,
**AND** numbers + delimiter respect R1; string fields (`quality`, `failure_reason`) use literal values.

(Previously: R4 image row columns ended at `pixels_per_100nm`; summary row ended at
`sim_box_counting_df`. No quality or bisection columns were present.)

#### Scenario 4.1 — Converged image row in batch CSV

- GIVEN batch image at index 0 with `quality = "converged"`, `bisection_iterations = 8`,
  `bisection_residual = 0.02`, `failure_reason = "none"`, `df_estimate = 1.75`
- WHEN batch CSV is exported
- THEN the row for index 0 ends with cells: `converged, 8, 0.02, none, 1.75`

#### Scenario 4.2 — Excluded image row in batch CSV

- GIVEN batch image at index 3 with `quality = "excluded"`, `failure_reason = "no_sign_change"`,
  null `df_estimate` and null `bisection_residual`
- WHEN batch CSV is exported
- THEN the row for index 3 ends with: `excluded, (empty), (empty), no_sign_change, (empty)`

#### Scenario 4.3 — Legacy batch row (no quality field)

- GIVEN a `FraktalBatchImage` row from before migration `0011`
  (quality defaults to "converged", diagnostic fields are null)
- WHEN batch CSV is exported
- THEN that row ends with: `converged, (empty), (empty), (empty), (empty)`
- AND no error is raised; CSV is well-formed

#### Scenario 4.4 — Summary row with quality counters

- GIVEN a batch of 10 images: 6 converged, 2 approximate, 1 excluded, 1 failed
- WHEN batch CSV is exported
- THEN the summary row contains `n_converged=6, n_approximate=2, n_excluded=1, n_failed=1`
- AND `mean_df_inclusive` is populated (mean over converged + approximate)
- AND existing summary fields (`n_images`, `mean_df`, etc.) are present and unchanged

#### Scenario 4.5 — Corrected count column in batch CSV (#449)

- GIVEN a batch image with `npo_corrected = 51.4` and a legacy image with
  `npo_corrected = NULL`
- WHEN batch CSV is exported
- THEN the first image's row ends with the cell `51.4` in the `npo_corrected` column
- AND the legacy image's row has an empty cell in that column
- AND the `n_particles_counted` cells are unchanged for both rows
