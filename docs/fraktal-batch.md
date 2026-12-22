# FRAKTAL Batch Analysis

Automate box-counting Df analysis across many projection images at once.
Perfect for analyzing the full output of a projection export (grid or
fibonacci) without calibrating each image by hand.

## How to use

1. Simulate an aggregate
2. Export projections (grid or fibonacci mode) → ZIP downloaded
3. Go to **FRAKTAL** in the project sidebar
4. Click **Try batch analysis** link on the single-image page
5. Drag and drop the ZIP
6. If the ZIP has metadata from our exporter, calibration is automatic
7. Click **Analyze batch** → results page with table + histogram + comparison card

## Auto-calibration

ZIPs produced by the projection export include a `metadata.json` with
`parameters.pixels_per_100nm`. The upload component detects this
client-side and shows a badge "Auto-calibrated from metadata: X px/100nm".
No user input needed.

For ZIPs from other sources (MATLAB direct export, manually assembled
collections), the upload form shows a manual `pixels_per_100nm` input.

## Autocalibrate dpo

Optional. When enabled, EACH image in the ZIP is analyzed with the
existing autocalibrate routine (Otsu + particle counting) to derive its
own primary particle diameter (#433) — a dpo resolved on one projection
does not serve the others (projections overlap particles differently at
every viewing angle). Each per-image result reports the dpo its image
actually used (`dpo_used` per image).

If an image's autocalibrate fails (e.g., pure noise), that image falls
back to the batch's `dpo_hint` and the batch continues — an
unresolvable image no longer fails the whole batch. When no positive
`dpo_hint` was supplied (the default external flow sends none), the
image records an error naming the missing hint instead of analyzing
with dpo=0.

## Sync vs async

- **N ≤ 30 images**: synchronous. Results returned immediately
  (typically under 30 seconds).
- **N > 30 images**: queued via Celery. The UI shows a progress bar
  with current/total + stage (autocalibrate → analyzing → aggregating).

## Output

Three views combined:

### 1. Batch Summary
Mean ± std Df, median, Q1/Q3, min/max. Plus calibration provenance
(source: metadata/manual/autocalibrate, pixels_per_100nm, dpo used).

### 2. Df Distribution (histogram)
- N < 5: histogram hidden (not enough data)
- 5 ≤ N < 10: Sturges' rule (`k = ceil(log2(n) + 1)`)
- N ≥ 10: Freedman-Diaconis rule (`bin_width = 2·IQR/n^(1/3)`)

### 3. Per-image table
Sortable columns: index, filename, azimuth, elevation, Df, kf, R², N
particles counted. Click any column header to sort ascending; click
again to reverse.

### 4. Df Comparison card (when sim linked)

When the ZIP filename matches `{uuid}_projections.zip` pattern OR you
provide a sim_id manually:

| Metric | Source | Typical |
| ------ | ------ | ------- |
| FRAKTAL mean | 2D box-counting of N projections | lower |
| Sim target | user-specified Df target | user-defined |
| Sim 3D box-counting | engine's own box-counting on the 3D aggregate | higher |

> Note: 2D projection fractal dimension is systematically lower than
> the 3D aggregate Df (Sorensen 1992). Typical gap: 0.1–0.3. This is
> expected and does NOT indicate simulation error.

## Direct analysis from the simulation page

The simulation detail page has its own direct route into the batch
analysis: the "Analyze projections" button opens a panel with the same
options the projection export offers (grid az/el step, fibonacci n,
image size, algorithm) and launches the whole flow in one action — the
server renders the projections and creates the batch (origin
`simulation`), with no ZIP export and no upload. Progress is reported
per view ("Analyzing view X of Y"); the result links to the regular
batch view (drill-down, PNG, CSV, distributions).

A simulation does not need to belong to a parametric study to use this
path, and polydisperse simulations work directly: the batch dpo hint is
the `primary_particle_diameter_nm` distribution center (#460). The
guardrails match the study flow: the simulation must be completed with
geometry, and the same total-view cap and broker-fallback rules apply.

The ZIP upload page remains available unchanged for external images and
photographs.

## Legacy single-image mode

The original single-image FRAKTAL workflow is unchanged. Access it
from the same FRAKTAL page — the batch CTA only adds a link to the
batch route.

## Related specs

- `openspec/specs/fraktal-batch-contract.md` — the observable contract
- `openspec/changes/archive/fraktal-batch-analysis-2026-04-24/` — change history
