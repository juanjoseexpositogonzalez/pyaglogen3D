## ADDED Requirements

### Requirement: R-DELTA-L. Migration 0016 records a simulation batch's projection configuration — additive

`FraktalBatch` MUST gain `projection_mode` (string, blank by default) and `projection_config` (JSON, nullable). A batch created by the server-side simulation flow (R-DELTA-S, R-DELTA-K) MUST store the projection mode and the normalized config it rendered with. Existing rows and uploaded (`origin="external"`) batches MUST keep a blank mode and a null config; the migration MUST NOT rewrite existing data.

#### Scenario: A new simulation batch stores its configuration

- GIVEN a single-simulation analysis with `mode: "grid"` and `config: {az_step: 360, el_step: 360, img_size: 64}`
- WHEN the job creates the batch
- THEN `projection_mode == "grid"` and `projection_config == {img_size: 64, az_step: 360.0, el_step: 360.0}`
