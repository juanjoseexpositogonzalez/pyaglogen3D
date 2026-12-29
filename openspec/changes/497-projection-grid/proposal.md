# 497-projection-grid

## Why

The product asks for the same thing — a grid of projection directions — in two
incompatible ways. The simulation page asks for a **number of points**
(`n_az × n_el`, the engine's R1 grid with both poles deduplicated); the batch
export and the two analysis panels ask for an **angle step** (`az_step` /
`el_step`, a sweep over `az ∈ [0, 360)` and `el ∈ [-90, 90]` with no dedup).
The two do not agree: 30°/30° is 84 directions with repeated poles, while
`n_az=12, n_el=7` is 62.

The owner's request (#497, verbatim in the issue) is that the user choose
either form, in all three screens. The decision attached to it is that the
count form keeps R1 semantics everywhere — poles deduplicated — and that the
step form stays exactly as it is today.

Round 1 of the adversarial review then surfaced what the first implementation
had missed: an unbounded count form (`n_az=999999` queued 651k renders), and a
grid finer than one point per whole degree, which collides on filenames that
round the direction to integer degrees.

## What Changes

- `batch-projection-export` — **Mode Config Validation** (MODIFIED): `grid`
  accepts either `{n_az, n_el}` (strict integers, `1 ≤ n_az ≤ 360`,
  `2 ≤ n_el ≤ 181`) or `{az_step, el_step}` (`[1, 360]`), never both and never
  half of one; `legacy` keeps the step form only. The caps are the
  name-collision bound, not a performance preference.
- `batch-projection-export` — **Frontend Selection Panel** (MODIFIED): the
  panel offers a *Grid definition* selector and bounds the point inputs the
  way the backend bounds them, so an out-of-range grid is refused in the form
  instead of as a 400.
- `projection-export-contract` — **R8** (MODIFIED): the single-simulation
  export validates the same two forms with the same caps and the same
  ambiguity rejection. R1 is untouched: the count form *is* R1.
- `hemisphere-grid-viz` — **Mode Independence** (MODIFIED): the grid scenario
  is corrected to what the component is actually given. The viz draws the
  upper hemisphere, so a 32-direction R1 grid reaches it as its 21 upper
  directions — the whole sphere was never passed to it. The point counts also
  stop being flattened into `az_step/el_step` on the way in: R1 elevations are
  `linspace(-90, +90, n_el)`, which a step loop anchored at El=0 cannot
  express (for even `n_el` there is no El=0 row at all).
- Out of scope (owner's S5): no pole dedup is added to the step form,
  `fibonacci` and `legacy` are untouched, and R1 itself does not change.
