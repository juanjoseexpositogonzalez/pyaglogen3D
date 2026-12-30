/**
 * The 3D estimators a batch study can compute after each simulation (#510).
 *
 * The order is the backend's (`services/fractal_estimators.py::ESTIMATOR_NAMES`):
 * the request lists them in this order whatever order they were picked in.
 */
export const FRACTAL_ESTIMATORS = [
  { name: 'ph0', label: 'PH₀' },
  { name: 'ahlfors', label: 'Ahlfors' },
  { name: 'sandbox', label: 'Sandbox' },
  { name: 'correlation', label: 'Correlation' },
  { name: 'lacunarity', label: 'Lacunarity' },
] as const

export type FractalEstimatorName = (typeof FRACTAL_ESTIMATORS)[number]['name']

/** The selection in the backend's order. */
export function orderedEstimators(
  selected: ReadonlySet<FractalEstimatorName>,
): FractalEstimatorName[] {
  return FRACTAL_ESTIMATORS.map((e) => e.name).filter((n) => selected.has(n))
}
