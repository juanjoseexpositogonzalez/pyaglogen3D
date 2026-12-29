## ADDED Requirements

### Requirement: R14 — Low-Df dimers gate

For `tunable_cc`, when the target Df is below `LOW_DF_NEEDS_DIMERS = 1.4`, the seed type MUST be `dimers` in the request, with no kf condition (Phase 0: dimers matched or beat monomers at every kf in {1.0, 1.3, 1.6, 1.8} for targets 1.0–1.4). The single form MUST hold its seed-type control at `dimers`, disabled, with a sentence that says the selection was changed (or held, when the stored value already was `dimers`) and carries the measured numbers. The batch form MUST read the lowest Df the sweep reaches (the engine default 1.8 when `target_df` is not swept): a seed variation lacking `dimers` MUST sweep `dimers` too, and a sweep with no seed variation MUST send `seed_type: ["dimers"]` with a sentence that says the study will run dimers. The single form's `tunable_cc` Df control MUST accept targets down to 1.0.

#### Scenario R14.1 — The single form changes monomers to dimers below 1.4

- GIVEN `algorithm = "tunable_cc"` and the reader chose `monomers`
- WHEN the target Df is set to 1.2
- THEN the control shows `dimers`, disabled, the note says it was changed for Df below 1.4 with the numbers 1.05 and 1.18
- AND the submitted payload carries `seed_type = "dimers"`

#### Scenario R14.2 — The gate ends at 1.4

- GIVEN `algorithm = "tunable_cc"`
- WHEN the target Df is 1.4
- THEN the control is enabled and the note is empty

#### Scenario R14.3 — A low sweep adds dimers

- GIVEN `base_algorithm = "tunable_cc"`, a seed variation holding `monomers` and `target_df` swept over `{1.2, 1.8}`
- WHEN the study is submitted
- THEN `parameter_grid.seed_type == ["monomers", "dimers"]`

#### Scenario R14.4 — A low sweep with no seed variation runs dimers

- GIVEN `base_algorithm = "tunable_cc"`, no seed variation and `target_df` swept over `{1.1, 1.3}`
- WHEN the study is submitted
- THEN `parameter_grid.seed_type == ["dimers"]` and the note says the study will run dimers, not that a selection changed
