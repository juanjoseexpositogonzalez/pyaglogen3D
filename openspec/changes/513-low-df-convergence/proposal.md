# #513 — Tunable CC reaches a target Df near 1

## Why

Production study «Df sweep» (`tunable_cc`, dimers, N=500, kf 1.3, Df 1.10–2.90) measured a mean error of +0.38 at Df 1.1–1.2, +0.26 at 1.2–1.3 and +0.17 at 1.3–1.4: the measured Df floored near 1.45 whatever was asked. Its merge traces show the cause: below 1.5 random placement exhausts its retries and `march_inward_merge` lands at 0.70 × the required centre-of-mass distance, because it never rotates cluster A and rotates B at random. The single-simulation form could not even ask for Df < 1.4 (slider floor). The persona asked that, for Df close to 1, «bien en la simulación individual o en batch, la Df se acerque lo máximo posible a la impuesta».

## What Changes

- Engine: for `target_df < 1.5`, half of the `march_inward_merge` attempts align both clusters' long axes with the merge direction (tilted 0°–81°), behind `CC_TUNABLE_USE_TIP_TO_TIP` (default on). Targets at or above 1.5 are unchanged byte for byte.
- Frontend: a low-Df dimers gate, `LOW_DF_NEEDS_DIMERS = 1.4` with no kf condition, in the single form and the batch sweep, reusing the #341/#342 mechanics; the `tunable_cc` Df slider floor goes from 1.4 to 1.0.
- Evidence: Phase 0 diagnostics `cc_low_df_seed_type`, `cc_low_df_tip_to_tip`, `cc_low_df_gate_sweep` (576 runs).
