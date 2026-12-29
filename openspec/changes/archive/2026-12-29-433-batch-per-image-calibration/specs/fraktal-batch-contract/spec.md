# Delta: fraktal-batch-contract

## RENAMED Requirements

- FROM: `### Requirement: R3. One-shot dpo auto-calibration reused across the batch`
- TO: `### Requirement: R3. Per-image dpo auto-calibration for the batch`

## MODIFIED Requirements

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

## MODIFIED Requirements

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
