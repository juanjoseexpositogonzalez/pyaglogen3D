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
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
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
import { GRID_MAX_AZ, GRID_MAX_EL } from '@/lib/projection-grid'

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
  // #497: grid by angle step (default, unchanged) or by number of points.
  const [gridBy, setGridBy] = useState<'points' | 'steps'>('steps')
  const [nAz, setNAz] = useState(10)
  const [nEl, setNEl] = useState(5)
  const [fibN, setFibN] = useState(50)
  const [imgSize, setImgSize] = useState(512)
  const [algorithm, setAlgorithm] =
    useState<FraktalBatchAlgorithm>('granulated_2012')
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState({ current: 0, total: 0 })
  const [outcome, setOutcome] = useState<AnalyzeSimulationsOutcome | null>(null)
  const [error, setError] = useState<string | null>(null)
  // #512: the whole study ("all"), skipping what is analyzed unless forced.
  const [wholeStudy, setWholeStudy] = useState(false)
  const [force, setForce] = useState(false)

  // JD-A-001: selection must never survive a study change or a pruned list —
  // a stale id would make the POST fail with "do not belong to study".
  useEffect(() => {
    setSelected(new Set())
    setOutcome(null)
    setError(null)
  }, [studyId])

  // JD2-A-003: abort the poll when the panel unmounts.
  const abortRef = useRef<AbortController | null>(null)
  useEffect(() => {
    return () => {
      abortRef.current?.abort()
    }
  }, [])

  useEffect(() => {
    setSelected((prev) => {
      if (prev.size === 0) return prev
      const valid = new Set(simulations.map((s) => s.id))
      const next = new Set(Array.from(prev).filter((id) => valid.has(id)))
      return next.size === prev.size ? prev : next
    })
  }, [simulations])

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

  const safeInt = useCallback(
    (value: number, fallback: number, min: number, max: number) =>
      Number.isFinite(value) ? Math.min(max, Math.max(min, Math.round(value))) : fallback,
    []
  )

  const buildConfig = useCallback((): AnalyzeSimulationsConfig => {
    const base: AnalyzeSimulationsConfig = {
      img_size: safeInt(imgSize, 512, 64, 2048),
    }
    if (mode === 'fibonacci') return { ...base, n: safeInt(fibN, 50, 1, 200) }
    if (gridBy === 'points') {
      // #497: the point grid is bounded like the backend bounds it
      // (parse_points_grid): 181 elevations is one point per whole degree
      // over [-90, 90], and finer grids collide on the whole-degree
      // filenames. This panel clamps rather than blocking, as it does for
      // every other numeric field.
      return {
        ...base,
        n_az: safeInt(nAz, 10, 1, GRID_MAX_AZ),
        n_el: safeInt(nEl, 5, 2, GRID_MAX_EL),
      }
    }
    return {
      ...base,
      az_step: safeInt(azStep, 30, 1, 360),
      el_step: safeInt(elStep, 30, 1, 360),
    }
  }, [mode, gridBy, nAz, nEl, azStep, elStep, fibN, imgSize, safeInt])

  // Mirrors the backend view count (same accumulations, bounded loops) so the
  // caps are caught before the round trip — a ceil/floor mirror drifts for
  // non-integer steps and for el_step > 180 (JD2-B-001).
  const viewCount = useMemo(() => {
    if (mode === 'fibonacci') return safeInt(fibN, 50, 1, 200)
    if (gridBy === 'points') {
      // #497: R1 semantics — poles deduplicated. Same bounds as buildConfig,
      // so the preview counts the grid that is actually sent.
      const az = safeInt(nAz, 10, 1, GRID_MAX_AZ)
      const el = safeInt(nEl, 5, 2, GRID_MAX_EL)
      return az * (el - 2) + 2
    }
    const az = safeInt(azStep, 30, 1, 360)
    const el = safeInt(elStep, 30, 1, 360)
    let rings = 0
    for (let e = -90; e <= 90; e += el) rings += 1
    let azimuths = 0
    for (let a = 0; a < 360; a += az) azimuths += 1
    return azimuths * rings
  }, [mode, gridBy, nAz, nEl, azStep, elStep, fibN, safeInt])
  const totalImages = viewCount * selectedCount
  // With the whole study the backend resolves and caps the work itself.
  const capError = wholeStudy
    ? null
    : selectedCount > 50
      ? 'Maximum 50 simulations per job'
      : totalImages > 2000
        ? `Too many projections requested (${totalImages} > 2000)`
        : null

  const handleRun = useCallback(async () => {
    if ((!wholeStudy && selectedCount === 0) || running) return
    setRunning(true)
    setError(null)
    setOutcome(null)
    setProgress({ current: 0, total: wholeStudy ? 0 : selectedCount })
    const controller = new AbortController()
    abortRef.current = controller

    try {
      const response = await triggerAnalyzeSimulations(projectId, studyId, {
        simulation_ids: wholeStudy ? 'all' : Array.from(selected),
        mode,
        config: buildConfig(),
        algorithm,
        ...(wholeStudy && force ? { force: true } : {}),
      })
      const knownTotal = wholeStudy ? response.total_sims ?? 0 : selectedCount
      setProgress({ current: 0, total: knownTotal })

      if (response.job_id) {
        const result = await pollAnalyzeSimulationsStatus(
          response.job_id,
          (_p, current, total) =>
            // The status endpoint reports total 0 while the task is PENDING;
            // keep the client-known total so the UI never reads "0 of 0".
            setProgress({ current, total: total > 0 ? total : knownTotal }),
          2000,
          60 * 60 * 1000,
          controller.signal
        )
        setOutcome({ ...result, skipped: response.skipped })
      } else {
        // 200 synchronous fallback (broker down, small payload)
        setOutcome({ ...(response as AnalyzeSimulationsOutcome), status: 'done' })
      }
    } catch (err) {
      if (controller.signal.aborted) return
      setError(err instanceof Error ? err.message : 'Analyze simulations failed')
    } finally {
      if (!controller.signal.aborted) setRunning(false)
    }
  }, [algorithm, buildConfig, force, mode, projectId, running, selected, selectedCount, studyId, wholeStudy])

  return (
    <Panel
      title="Analyze simulations directly"
      hint="Renders the projections server-side and runs FRAKTAL: one batch per simulation, no export/upload."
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
          {/* #512: the whole study, resolved by the backend */}
          <label className="flex items-center gap-2 text-sm">
            <Checkbox
              checked={wholeStudy}
              onCheckedChange={(checked) => setWholeStudy(checked === true)}
              aria-label="Every completed simulation of the study"
            />
            Every completed simulation of the study
          </label>
          {wholeStudy && (
            <label className="flex items-center gap-2 pl-6 text-sm">
              <Checkbox
                checked={force}
                onCheckedChange={(checked) => setForce(checked === true)}
                aria-label="Re-analyze simulations already analyzed with this configuration"
              />
              Re-analyze simulations already analyzed with this configuration
            </label>
          )}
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
          <div className="space-y-2">
            {/* #497: choose how the grid is specified */}
            <div className="space-y-1">
              <Label htmlFor="analyze-grid-by" className="text-xs">
                Grid definition
              </Label>
              <Select
                id="analyze-grid-by"
                aria-label="Grid definition"
                value={gridBy}
                onChange={(e) => setGridBy(e.target.value as 'points' | 'steps')}
                options={[
                  { value: 'steps', label: 'Angle step (az_step / el_step)' },
                  { value: 'points', label: 'Number of points (n_az × n_el)' },
                ]}
              />
            </div>
            {gridBy === 'points' ? (
              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-1">
                  <Label htmlFor="analyze-n-az" className="text-xs">
                    Azimuth samples (n_az)
                  </Label>
                  <Input
                    id="analyze-n-az"
                    type="number"
                    min={1}
                    max={GRID_MAX_AZ}
                    value={nAz}
                    onChange={(e) => setNAz(Number(e.target.value))}
                    className="h-8"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="analyze-n-el" className="text-xs">
                    Elevation samples (n_el)
                  </Label>
                  <Input
                    id="analyze-n-el"
                    type="number"
                    min={2}
                    max={GRID_MAX_EL}
                    value={nEl}
                    onChange={(e) => setNEl(Number(e.target.value))}
                    className="h-8"
                  />
                </div>
              </div>
            ) : (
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
            )}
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
            {outcome.skipped !== undefined && (
              <p className="text-sm text-muted-foreground">
                {outcome.skipped} skipped (already analyzed)
              </p>
            )}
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
                      (sim {b.sim_id}, {b.n_images} images)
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

        {capError && <Callout tone="warning" title={capError} />}

        <Button
          onClick={handleRun}
          disabled={(!wholeStudy && selectedCount === 0) || running || capError !== null}
          className="w-full"
        >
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
