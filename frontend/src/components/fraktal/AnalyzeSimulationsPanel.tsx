'use client'

/**
 * #456 — direct simulation FRAKTAL analysis.
 *
 * Picks completed simulations from a study, asks for the projections (same
 * options the export panel offers: grid az/el step or fibonacci n, img_size,
 * plus the analysis algorithm) and runs the server-side flow: the backend
 * renders the projections and creates ONE FraktalBatch per simulation — no
 * ZIP export/upload round trip.
 */
import { useCallback, useMemo, useState } from 'react'
import Link from 'next/link'
import { Loader2, Play } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Progress } from '@/components/ui/progress'
import { Select } from '@/components/ui/select'
import { Callout } from '@/components/kit/Callout'
import { Panel } from '@/components/kit/Panel'
import {
  pollAnalyzeSimulationsStatus,
  triggerAnalyzeSimulations,
  type AnalyzeSimulationsConfig,
  type AnalyzeSimulationsOutcome,
  type FraktalBatchAlgorithm,
} from '@/lib/api'

export interface AnalyzeSimulationsSim {
  id: string
  name: string
}

export interface AnalyzeSimulationsPanelProps {
  projectId: string
  studyId: string
  simulations: AnalyzeSimulationsSim[]
}

type Mode = 'grid' | 'fibonacci'

const ALGORITHM_OPTIONS: { value: FraktalBatchAlgorithm; label: string }[] = [
  { value: 'granulated_2012', label: 'Granulated 2012 (Lapuerta)' },
  { value: 'voxel_2018', label: 'Voxel 2018' },
]

export function AnalyzeSimulationsPanel({
  projectId,
  studyId,
  simulations,
}: AnalyzeSimulationsPanelProps) {
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [mode, setMode] = useState<Mode>('grid')
  const [azStep, setAzStep] = useState(30)
  const [elStep, setElStep] = useState(30)
  const [fibN, setFibN] = useState(50)
  const [imgSize, setImgSize] = useState(512)
  const [algorithm, setAlgorithm] =
    useState<FraktalBatchAlgorithm>('granulated_2012')
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState({ current: 0, total: 0 })
  const [outcome, setOutcome] = useState<AnalyzeSimulationsOutcome | null>(null)
  const [error, setError] = useState<string | null>(null)

  const selectedCount = selected.size
  const allSelected = useMemo(
    () => simulations.length > 0 && selected.size === simulations.length,
    [selected, simulations.length]
  )

  const toggleSim = useCallback((id: string) => {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  const toggleAll = useCallback(() => {
    setSelected(allSelected ? new Set() : new Set(simulations.map((s) => s.id)))
  }, [allSelected, simulations])

  const buildConfig = useCallback((): AnalyzeSimulationsConfig => {
    const base: AnalyzeSimulationsConfig = { img_size: imgSize }
    if (mode === 'fibonacci') return { ...base, n: fibN }
    return { ...base, az_step: azStep, el_step: elStep }
  }, [mode, azStep, elStep, fibN, imgSize])

  const handleRun = useCallback(async () => {
    if (selectedCount === 0 || running) return
    setRunning(true)
    setError(null)
    setOutcome(null)
    setProgress({ current: 0, total: selectedCount })

    try {
      const response = await triggerAnalyzeSimulations(projectId, studyId, {
        simulation_ids: Array.from(selected),
        mode,
        config: buildConfig(),
        algorithm,
      })

      if (response.job_id) {
        const result = await pollAnalyzeSimulationsStatus(
          response.job_id,
          (_p, current, total) => setProgress({ current, total })
        )
        setOutcome(result)
      } else {
        // 200 synchronous fallback (broker down, small payload)
        setOutcome({ ...(response as AnalyzeSimulationsOutcome), status: 'done' })
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Analyze simulations failed')
    } finally {
      setRunning(false)
    }
  }, [algorithm, buildConfig, mode, projectId, running, selected, selectedCount, studyId])

  return (
    <Panel
      title="Analyze simulations directly"
      hint="Renders the projections server-side and runs FRAKTAL: one batch per simulation, no export/upload."
      data-testid="analyze-simulations-panel"
    >
      <div className="space-y-4">
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <Label className="text-xs">Simulations</Label>
            <Button type="button" variant="ghost" size="sm" onClick={toggleAll}>
              {allSelected ? 'Clear all' : 'Select all'}
            </Button>
          </div>
          <div className="max-h-48 overflow-y-auto rounded border">
            {simulations.map((sim) => (
              <label
                key={sim.id}
                className="flex items-center gap-2 px-3 py-1.5 text-sm"
              >
                <Checkbox
                  checked={selected.has(sim.id)}
                  onCheckedChange={() => toggleSim(sim.id)}
                  aria-label={`Select ${sim.name}`}
                />
                <span className="font-mono break-all">{sim.name}</span>
              </label>
            ))}
          </div>
          <p className="text-xs text-ink-muted">
            {selectedCount} of {simulations.length} selected
          </p>
        </div>

        <div className="space-y-1">
          <Label htmlFor="analyze-sims-mode" className="text-xs">
            Projection sampling
          </Label>
          <Select
            id="analyze-sims-mode"
            aria-label="Projection sampling"
            value={mode}
            onChange={(e) => setMode(e.target.value as Mode)}
            options={[
              { value: 'grid', label: 'Grid (Az × El)' },
              { value: 'fibonacci', label: 'Fibonacci lattice (uniform)' },
            ]}
          />
        </div>

        {mode === 'grid' ? (
          <div className="grid grid-cols-2 gap-2">
            <div className="space-y-1">
              <Label htmlFor="analyze-az-step" className="text-xs">
                Az step (°)
              </Label>
              <Input
                id="analyze-az-step"
                type="number"
                min={1}
                max={360}
                value={azStep}
                onChange={(e) => setAzStep(Number(e.target.value))}
                className="h-8"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="analyze-el-step" className="text-xs">
                El step (°)
              </Label>
              <Input
                id="analyze-el-step"
                type="number"
                min={1}
                max={180}
                value={elStep}
                onChange={(e) => setElStep(Number(e.target.value))}
                className="h-8"
              />
            </div>
          </div>
        ) : (
          <div className="space-y-1">
            <Label htmlFor="analyze-fib-n" className="text-xs">
              Number of directions (n)
            </Label>
            <Input
              id="analyze-fib-n"
              type="number"
              min={1}
              max={200}
              value={fibN}
              onChange={(e) => setFibN(Number(e.target.value))}
              className="h-8"
            />
          </div>
        )}

        <div className="grid grid-cols-2 gap-2">
          <div className="space-y-1">
            <Label htmlFor="analyze-img-size" className="text-xs">
              Image size (px)
            </Label>
            <Input
              id="analyze-img-size"
              type="number"
              min={64}
              max={2048}
              value={imgSize}
              onChange={(e) => setImgSize(Number(e.target.value))}
              className="h-8"
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="analyze-algorithm" className="text-xs">
              Algorithm
            </Label>
            <Select
              id="analyze-algorithm"
              aria-label="Algorithm"
              value={algorithm}
              onChange={(e) => setAlgorithm(e.target.value as FraktalBatchAlgorithm)}
              options={ALGORITHM_OPTIONS}
            />
          </div>
        </div>

        {running && (
          <div className="space-y-2" data-testid="analyze-sims-progress">
            <Progress
              value={
                progress.total > 0 ? (progress.current / progress.total) * 100 : 0
              }
            />
            <p className="text-sm text-muted-foreground">
              Processing simulation {progress.current} of {progress.total}
            </p>
          </div>
        )}

        {error && (
          <Callout tone="danger" title={error} />
        )}

        {outcome && (
          <div className="space-y-2" data-testid="analyze-sims-outcome">
            <Callout
              tone={outcome.failed_sims && outcome.failed_sims.length > 0 ? 'warning' : 'success'}
              title={`${outcome.batches?.length ?? 0} batch${(outcome.batches?.length ?? 0) === 1 ? '' : 'es'} created`}
            />
            <ul className="space-y-1 text-sm">
              {(outcome.batches ?? []).map((b) =>
                b.batch_id ? (
                  <li key={b.batch_id}>
                    <Link
                      href={`/projects/${projectId}/fraktal/batch/${b.batch_id}`}
                      className="underline"
                    >
                      Batch {b.batch_id}
                    </Link>{' '}
                    <span className="text-muted-foreground">
                      ({b.n_images} images)
                    </span>
                  </li>
                ) : null
              )}
            </ul>
            {(outcome.failed_sims ?? []).length > 0 && (
              <ul className="space-y-1 text-sm text-destructive">
                {(outcome.failed_sims ?? []).map((f) => (
                  <li key={f.sim_id}>
                    {f.sim_id}: {f.error}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        <Button onClick={handleRun} disabled={selectedCount === 0 || running} className="w-full">
          {running ? (
            <Loader2 className="h-4 w-4 mr-2 animate-spin" />
          ) : (
            <Play className="h-4 w-4 mr-2" />
          )}
          Analyze simulations
        </Button>
      </div>
    </Panel>
  )
}
