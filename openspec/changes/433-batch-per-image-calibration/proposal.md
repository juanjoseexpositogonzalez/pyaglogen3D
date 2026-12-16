# 433-batch-per-image-calibration

## Why

The TFM comparison (issue #433, Phase 0 corpus) measured the batch FRAKTAL path at a 24.2% projection failure rate where MATLAB gives 3.2%. The Phase 0 diagnostics isolated the dominant cause: with `autocalibrate_dpo: true`, the batch calibrates ONE dpo on `image[0]` (retry `image[N/2]`) and applies it to every image — but a dpo resolved for one projection does not serve the other thirty. The same corpus through per-image calibration (what the single-image path has always done) fails at 3.1%. Additionally, the one-shot policy makes an unresolvable `image[0]` poison the whole batch (HTTP 400) where per-image calibration degrades only that image (falling back to `dpo_hint`).

## What Changes

- `fraktal-batch-contract` R3 is MODIFIED: `autocalibrate_dpo: true` now calibrates dpo PER IMAGE (each image's own `estimate_particles_and_dpo`, falling back to `dpo_hint` for images whose particles cannot be resolved). The one-shot policy (image[0], retry image[N/2], batch 400 on double failure) is replaced; the batch-level `dpo_used` becomes the starting `dpo_hint` and each result's `dpo_used` carries what that image actually used; `autocalibrate_source` gains the `per_image` tag (no single calibration index).
- R3 is RENAMED (#443): FROM the canonical "R3. One-shot dpo auto-calibration reused across the batch" TO "R3. Per-image dpo auto-calibration for the batch" — the title now states what the body mandates.
- R10 (single-image endpoint) and every other requirement are untouched.
