# Delta: fraktal-batch-contract

## MODIFIED Requirements

### Requirement: R3. One-shot dpo auto-calibration reused across the batch

**GIVEN** batch mode with `autocalibrate_dpo: true`,
**WHEN** the orchestrator prepares the batch,
**THEN** `estimate_particles_and_dpo` SHALL be called on **each image** with that image's own scale, resolving a per-image dpo,
**AND** each image's analyzer call uses that image's resolved dpo,
**AND** when an image's particles cannot be resolved, that image SHALL fall back to the request's `dpo_hint` (the batch continues; no batch-level failure arises from calibration),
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
