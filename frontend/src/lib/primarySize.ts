import type { SimulationAlgorithm, DistributionValue } from '@/lib/types'
import { distributionValueError } from '@/lib/distributionShape'
import type { DistributionValueError } from '@/lib/distributionShape'

/**
 * #460 — the algorithms whose per-primary sizes the user distributes in nm
 * (S5: everyone that consumed `radius_min`/`radius_max` per-primary).
 * fracval keeps its `geometric_std` mechanism; limiting/box_rfa/imported
 * carry no per-primary sizes.
 */
export const PRIMARY_SIZE_ALGORITHMS: readonly SimulationAlgorithm[] = [
  'dla',
  'cca',
  'ballistic',
  'ballistic_cc',
  'tunable',
  'tunable_cc',
  'gcca',
] as const

/**
 * The distribution's center in nm — the fixed value, the normal mean, or
 * the uniform midpoint. This is the number the form mirrors into
 * `primary_particle_diameter_nm` (the nm scale results are read in) and
 * the same reference the backend converts nm→engine units with (D1).
 * `null` when the boxes are still empty.
 */
export function primarySizeCenterNm(value: DistributionValue): number | null {
  if (value.mode === 'fixed') return value.value
  if (value.mode === 'normal') return value.mean
  if (value.min !== null && value.max !== null) return (value.min + value.max) / 2
  return null
}

/**
 * The submit gate for the primary-size selector (#460): the shared shape
 * rules, plus the engine-parity rule the backend also enforces — a normal
 * with 3σ >= μ would let the truncated support [μ−3σ, μ+3σ] reach zero and
 * sample non-positive radii.
 */
export function primarySizeError(value: DistributionValue): DistributionValueError | null {
  const broken = distributionValueError(value)
  if (broken) return broken
  if (value.mode === 'normal' && value.mean !== null && value.std !== null) {
    if (3 * value.std >= value.mean) {
      return {
        field: 'std',
        message:
          `3·σ must stay below μ so the sampled sizes stay positive: ` +
          `got 3σ = ${(3 * value.std).toLocaleString()} nm ≥ μ = ${value.mean.toLocaleString()} nm — ` +
          `sizes would reach zero`,
      }
    }
  }
  return null
}
