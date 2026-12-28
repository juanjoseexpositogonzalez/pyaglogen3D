/**
 * Grid direction generators for projection modes.
 *
 * Produces arrays of {az, el} (degrees) for the upper hemisphere (El ∈ [0, 90]).
 */

import type { ProjectionMode, ModeChangeConfig } from '@/components/projection/ProjectionControls'

// ---------------------------------------------------------------------------
// Config types
// ---------------------------------------------------------------------------
export interface GridConfig {
  az_step: number
  el_step: number
}

export interface FibonacciConfig {
  n: number
}

/**
 * #497 — the grid given as point counts, the form the engine's R1 grid takes
 * (`aglogen_core/engine/src/projection/directions.rs::generate_grid`).
 *
 * It is NOT a step grid: elevations are `linspace(-90, +90, n_el)` with both
 * poles dedup'd, so for even `n_el` there is no El=0 row at all. That is why
 * counts travel as counts instead of being flattened into `az_step/el_step`.
 */
export interface PointsGridConfig {
  n_az: number
  n_el: number
}

export type ProjectionGridConfig = GridConfig | FibonacciConfig | PointsGridConfig

// ---------------------------------------------------------------------------
// Point-count bounds (#497) — one copy, shared by the four panels
// ---------------------------------------------------------------------------

/**
 * Upper bounds of the point-count grid. They are the frontend copy of the
 * backend's `GRID_MAX_AZ` / `GRID_MAX_EL`
 * (`apps/simulations/services/projection.py::parse_points_grid`): projection
 * filenames round the direction to whole degrees, so a grid finer than one
 * point per degree produces colliding names. 360 azimuths and 181 elevations
 * (-90..90 inclusive) are exactly that limit.
 */
export const GRID_MAX_AZ = 360
export const GRID_MAX_EL = 181

export interface PointsGridValidation {
  /** The counts actually sent: rounded, because the backend takes integers. */
  n_az: number
  n_el: number
  /** `n_el < 2` — both poles are required. */
  tooFewRings: boolean
  /** Above {@link GRID_MAX_AZ} / {@link GRID_MAX_EL}. */
  overCap: boolean
  /** Either problem; the submit gate. */
  invalid: boolean
}

/**
 * Round and bound a point-count grid the way the backend does (#497).
 *
 * Rounding comes first and is what gets sent: `int()` on the server truncates,
 * so a form that forwarded 10.6 verbatim would be refused, and one that
 * truncated locally would silently export a different grid than the preview
 * showed. Rounding once, here, keeps preview and payload on the same grid.
 */
export function validatePointsGrid(
  nAz: number,
  nEl: number,
): PointsGridValidation {
  const n_az = Number.isFinite(nAz) ? Math.round(nAz) : NaN
  const n_el = Number.isFinite(nEl) ? Math.round(nEl) : NaN
  const unusable = !Number.isFinite(n_az) || !Number.isFinite(n_el)
  const tooFewRings = unusable || n_el < 2 || n_az < 1
  const overCap = !unusable && (n_az > GRID_MAX_AZ || n_el > GRID_MAX_EL)
  return { n_az, n_el, tooFewRings, overCap, invalid: tooFewRings || overCap }
}

/** The message shown when {@link validatePointsGrid} reports `overCap`. */
export const GRID_CAP_MESSAGE =
  `The grid is capped at ${GRID_MAX_AZ} azimuth and ${GRID_MAX_EL} elevation ` +
  `samples — finer grids collide on whole-degree filenames`

// ---------------------------------------------------------------------------
// Grid mode
// ---------------------------------------------------------------------------
function computeGrid(config: GridConfig): Array<{ az: number; el: number }> {
  const { az_step, el_step } = config
  if (az_step <= 0 || el_step <= 0) return []

  const dirs: Array<{ az: number; el: number }> = []

  for (let el = 0; el < 90; el += el_step) {
    for (let az = 0; az < 360; az += az_step) {
      dirs.push({ az, el })
    }
  }

  // Pole: single point at El=90 (avoid az duplication)
  if (90 % el_step === 0 || el_step <= 90) {
    dirs.push({ az: 0, el: 90 })
  }

  return dirs
}

/**
 * #497 — the upper hemisphere of the engine's R1 point-count grid.
 *
 * Mirrors `generate_grid(n_az, n_el)` exactly and then keeps `el >= 0`, which
 * is the half the hemisphere viz draws:
 * - elevations `-90 + 180*i/(n_el-1)` for `i in 0..n_el`, endpoints pinned to
 *   ±90 so the poles carry no float drift;
 * - azimuths `360*j/n_az` for `j in 0..n_az` on every non-pole row;
 * - the north pole is a single direction regardless of `n_az`.
 */
function computePointsGrid(
  config: PointsGridConfig,
): Array<{ az: number; el: number }> {
  const { n_az, n_el } = config
  if (!Number.isInteger(n_az) || !Number.isInteger(n_el)) return []
  if (n_az < 1 || n_el < 2) return []

  const dirs: Array<{ az: number; el: number }> = []
  for (let i = 0; i < n_el; i++) {
    let el: number
    if (i === 0) el = -90
    else if (i === n_el - 1) el = 90
    else el = -90 + (180 * i) / (n_el - 1)

    if (el < 0) continue

    if (Math.abs(Math.abs(el) - 90) < 1e-12) {
      // Pole: a single direction regardless of n_az.
      dirs.push({ az: 0, el: 90 })
    } else {
      for (let j = 0; j < n_az; j++) {
        dirs.push({ az: (360 * j) / n_az, el })
      }
    }
  }
  return dirs
}

// ---------------------------------------------------------------------------
// Fibonacci mode — golden angle lattice on upper hemisphere
// ---------------------------------------------------------------------------
function computeFibonacci(config: FibonacciConfig): Array<{ az: number; el: number }> {
  const { n } = config
  if (n <= 0) return []
  if (n === 1) return [{ az: 0, el: 90 }]

  const phi = Math.PI * (3 - Math.sqrt(5)) // golden angle in radians
  const dirs: Array<{ az: number; el: number }> = []

  for (let i = 0; i < n; i++) {
    // y goes from 1 (pole) to 0 (equator) for upper hemisphere
    const y = 1 - i / (n - 1)
    const radius = Math.sqrt(1 - y * y)
    const theta = phi * i

    const x = Math.cos(theta) * radius
    const z = Math.sin(theta) * radius

    let az = (Math.atan2(z, x) * 180) / Math.PI
    if (az < 0) az += 360

    const el = (Math.asin(y) * 180) / Math.PI

    dirs.push({ az, el })
  }

  return dirs
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/**
 * Convert raw control values (from ProjectionControls.onModeChange) to the
 * {@link ProjectionGridConfig} expected by {@link computeGridDirections}.
 *
 * Every form passes through unchanged. Point counts are deliberately NOT
 * turned into `az_step/el_step`: the R1 grid puts its elevations on
 * `linspace(-90, +90, n_el)`, which a step loop anchored at El=0 cannot
 * reproduce (for even `n_el` the El=0 row does not exist). The expansion
 * happens in {@link computeGridDirections}, against the engine's own rule.
 */
export function modeConfigToGridConfig(
  // Kept for call-site symmetry with computeGridDirections; every form now
  // passes through, so the mode no longer selects a conversion.
  _mode: ProjectionMode,
  config: ModeChangeConfig,
): ProjectionGridConfig {
  return config as ProjectionGridConfig
}

/**
 * Derive generated directions (with synthetic projectionId) from an
 * {@link ExportProjectionsPayload}. Used after a successful export to
 * populate the hemisphere's generated-dot layer.
 */
export function deriveGeneratedDirections(
  payload: {
    mode?: string
    n_az?: number
    n_el?: number
    n?: number
    // #497: grid by angle step (grid mode) and the legacy sweep steps.
    az_step?: number
    el_step?: number
    azimuth_step?: number
    elevation_step?: number
    // The legacy export payload also carries its range. It is accepted and not
    // read here: the derivation rebuilds the full grid from the steps, which is
    // what `computeGrid` promises. Naming them keeps callers from casting.
    azimuth_start?: number
    azimuth_end?: number
    elevation_start?: number
    elevation_end?: number
  },
): Array<{ az: number; el: number; projectionId: string }> {
  const mode = (payload.mode ?? '') as ProjectionMode
  let config: ProjectionGridConfig

  if (mode === 'grid' && payload.n_az && payload.n_el) {
    config = modeConfigToGridConfig('grid', {
      n_az: payload.n_az,
      n_el: payload.n_el,
    })
  } else if (mode === 'grid' && payload.az_step && payload.el_step) {
    config = { az_step: payload.az_step, el_step: payload.el_step }
  } else if (mode === 'fibonacci' && payload.n) {
    config = { n: payload.n }
  } else if (mode === 'legacy' && payload.azimuth_step && payload.elevation_step) {
    config = { az_step: payload.azimuth_step, el_step: payload.elevation_step }
  } else {
    return []
  }

  const dirs = computeGridDirections(mode, config)
  return dirs.map((d) => ({
    ...d,
    projectionId: `az${Math.round(d.az)}_el${Math.round(d.el)}`,
  }))
}

/**
 * Compute direction grid for the given projection mode and config.
 *
 * In `grid` mode the config carries either point counts (#497, expanded with
 * the engine's R1 rule) or angle steps (the pre-existing step loop). `legacy`
 * is steps only: the sweep never takes point counts, so a stray `n_az` there
 * must not switch grids — the same gate the backend applies in
 * `_compute_directions`.
 */
export function computeGridDirections(
  mode: ProjectionMode,
  config: ProjectionGridConfig,
): Array<{ az: number; el: number }> {
  switch (mode) {
    case 'grid':
      if ('n_az' in config) return computePointsGrid(config)
      return computeGrid(config as GridConfig)
    case 'legacy':
      return computeGrid(config as GridConfig)
    case 'fibonacci':
      return computeFibonacci(config as FibonacciConfig)
    default:
      return []
  }
}
