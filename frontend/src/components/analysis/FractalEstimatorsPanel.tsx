'use client'

/**
 * #486 — PH₀ and Ahlfors, on demand, for one simulation.
 *
 * Two estimators that #467 delivered to the engine and nobody could see.
 * They are computed on request (Phase 0 timed both at ≤0.01 s, so there is
 * no job to wait on) and each answers for itself.
 *
 * The honest part, and the reason this panel reads the way it does: with the
 * defaults the §7 validation used, PH₀ needs roughly 200 primaries and
 * Ahlfors roughly 300. Below that the engine refuses, and a refusal is shown
 * as a refusal — its own sentence, never a dash standing in for a number and
 * never a zero. On a 100-particle run that is what the panel will say, and
 * that is correct behaviour rather than a failure.
 *
 * The four parameters that govern those refusals are exposed (D6) so someone
 * who knows what they are doing can measure a smaller aggregate anyway. The
 * moment any of them leaves its default, the result carries the warning that
 * the measure approaches the monomer scale — the very thing #467's
 * saturation rule exists to avoid — and stops being comparable with §7 (D7).
 */
import { useCallback, useState } from 'react'
import { Loader2, Sigma } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Callout } from '@/components/kit/Callout'
import { Num } from '@/components/kit/Num'
import { Panel } from '@/components/kit/Panel'
import {
  simulationsApi,
  type FractalEstimatorParameters,
  type FractalEstimatorsResult,
} from '@/lib/api'

export interface FractalEstimatorsPanelProps {
  projectId: string
  simulationId: string
}

/** The values #467's §7 validation was run with. */
const DEFAULTS: FractalEstimatorParameters = {
  m_min: 30,
  max_fraction: 0.2,
  min_count: 10,
  r_max_factor: 0.5,
}

const FIELDS: Array<{
  key: keyof FractalEstimatorParameters
  label: string
  step: number
  min: number
  max: number
  hint: string
}> = [
  { key: 'm_min', label: 'PH₀ m_min', step: 1, min: 4, max: 5000, hint: 'smallest subsample size' },
  { key: 'max_fraction', label: 'PH₀ max_fraction', step: 0.05, min: 0.01, max: 1, hint: 'largest subsample, as a fraction of N' },
  { key: 'min_count', label: 'Ahlfors min_count', step: 1, min: 1, max: 1000, hint: 'neighbours required at the smallest radius' },
  { key: 'r_max_factor', label: 'Ahlfors r_max_factor', step: 0.1, min: 0.01, max: 10, hint: 'largest radius, as a fraction of Rg' },
]

export function FractalEstimatorsPanel({
  projectId,
  simulationId,
}: FractalEstimatorsPanelProps) {
  const [params, setParams] = useState<FractalEstimatorParameters>(DEFAULTS)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [result, setResult] = useState<FractalEstimatorsResult | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const run = useCallback(async () => {
    setRunning(true)
    setError(null)
    try {
      setResult(await simulationsApi.getFractalEstimators(projectId, simulationId, params))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Estimators failed')
    } finally {
      setRunning(false)
    }
  }, [projectId, simulationId, params])

  const setField = useCallback(
    (key: keyof FractalEstimatorParameters, raw: string) => {
      const value = Number(raw)
      setParams((prev) => ({ ...prev, [key]: Number.isFinite(value) ? value : prev[key] }))
    },
    []
  )

  return (
    <Panel
      title="PH₀ and Ahlfors estimators"
      hint="Persistent-homology dimension and the Ahlfors regularity diagnostic, computed on request"
    >
      <div className="space-y-4" data-testid="fractal-estimators-panel">
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={run} disabled={running}>
            {running ? (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
            ) : (
              <Sigma className="mr-2 h-4 w-4" aria-hidden="true" />
            )}
            Calculate
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setShowAdvanced((v) => !v)}
            aria-expanded={showAdvanced}
          >
            {showAdvanced ? 'Hide parameters' : 'Advanced parameters'}
          </Button>
        </div>

        {showAdvanced && (
          <div className="grid grid-cols-2 gap-3" data-testid="estimator-parameters">
            {FIELDS.map((field) => (
              <div key={field.key} className="space-y-1">
                <Label htmlFor={`est-${field.key}`} className="text-xs">
                  {field.label}
                </Label>
                <Input
                  id={`est-${field.key}`}
                  type="number"
                  step={field.step}
                  min={field.min}
                  max={field.max}
                  value={params[field.key]}
                  onChange={(e) => setField(field.key, e.target.value)}
                  className="h-8"
                />
                <p className="text-[11px] text-ink-muted">{field.hint}</p>
              </div>
            ))}
            <p className="col-span-2 text-[11px] text-ink-muted">
              With these defaults PH₀ needs roughly 200 primaries and Ahlfors
              roughly 300. Lowering them measures smaller aggregates, at the
              cost explained with the result.
            </p>
          </div>
        )}

        {error && <Callout tone="danger" title={error} />}

        {result && (
          <div className="space-y-3" data-testid="estimator-results">
            {!result.defaults && (
              <Callout tone="warning" title="Measured away from the validated defaults">
                These numbers were taken with parameters below the ones the §7
                validation used: the estimate approaches the monomer scale —
                what the saturation rule exists to avoid — and is no longer
                comparable with that validation.
              </Callout>
            )}

            <section aria-label="PH0 result" className="rounded-md border border-line p-3">
              <h3 className="m-0 text-[13px] font-semibold">PH₀ dimension</h3>
              {result.ph0.measured ? (
                <p className="mt-1 text-sm">
                  <Num value={result.ph0.dimension} digits={3} /> ±{' '}
                  <Num value={result.ph0.dimension_stderr} digits={3} />{' '}
                  <span className="text-ink-muted">
                    (R² <Num value={result.ph0.r2} digits={3} />)
                  </span>
                </p>
              ) : (
                <p className="mt-1 text-sm" data-testid="ph0-refusal">
                  <span className="font-medium">No measurement.</span>{' '}
                  <span className="text-ink-muted">{result.ph0.error}</span>
                </p>
              )}
              {result.ph0.warnings.map((w) => (
                <p key={w} className="mt-1 text-[11px] text-amber-600 dark:text-amber-400">
                  {w}
                </p>
              ))}
            </section>

            <section aria-label="Ahlfors result" className="rounded-md border border-line p-3">
              <h3 className="m-0 text-[13px] font-semibold">Ahlfors regularity</h3>
              {result.ahlfors.measured ? (
                <>
                  <p className="mt-1 text-sm">
                    {/* The ratio decides whether to trust PH₀, so it leads. */}
                    <span className="font-medium">
                      C/c <Num value={result.ahlfors.regularity_ratio} digits={2} />
                    </span>{' '}
                    <span className="text-ink-muted">
                      — Q <Num value={result.ahlfors.Q} digits={3} />, local slopes{' '}
                      <Num value={result.ahlfors.slope_mean} digits={3} /> ±{' '}
                      <Num value={result.ahlfors.slope_std} digits={3} />
                    </span>
                  </p>
                  <p className="mt-1 text-[11px] text-ink-muted">
                    The ratio is what says whether the aggregate is regular enough
                    for the PH₀ estimate to mean what it claims.
                  </p>
                </>
              ) : (
                <p className="mt-1 text-sm" data-testid="ahlfors-refusal">
                  <span className="font-medium">No measurement.</span>{' '}
                  <span className="text-ink-muted">{result.ahlfors.error}</span>
                </p>
              )}
            </section>

            <p className="text-[11px] text-ink-muted">
              Measured over {result.n_centers} monomer centres.
            </p>
          </div>
        )}
      </div>
    </Panel>
  )
}
