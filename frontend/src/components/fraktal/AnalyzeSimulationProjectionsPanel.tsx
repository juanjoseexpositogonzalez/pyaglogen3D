'use client'

/**
 * #472 — direct FRAKTAL analysis from a single simulation page.
 *
 * The "Analyze projections" button opens this panel instead of sending the
 * user to the ZIP upload form: pick the views (same options the export offers),
 * launch, and the server renders the projections and creates the FraktalBatch
 * in one action (endpoint -> 202 job -> fraktal-status polling).
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { Loader2, Play } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Progress } from '@/components/ui/progress'
import { Select } from '@/components/ui/select'
import { Callout } from '@/components/kit/Callout'
import {
  pollAnalyzeSimulationsStatus,
  triggerAnalyzeSimulationProjections,
  type AnalyzeSimulationsOutcome,
  type FraktalBatchAlgorithm,
} from '@/lib/api'
import { GRID_MAX_AZ, GRID_MAX_EL } from '@/lib/projection-grid'

export interface AnalyzeSimulationProjectionsPanelProps {
  projectId: string
  simulationId: string
}

const ALGORITHM_OPTIONS: { value: FraktalBatchAlgorithm; label: string }[] = [
  { value: 'granulated_2012', label: 'Granulated 2012 (Lapuerta)' },
  { value: 'voxel_2018', label: 'Voxel 2018' },
]

export function AnalyzeSimulationProjectionsPanel({
  projectId,
  simulationId,
}: AnalyzeSimulationProjectionsPanelProps) {
  const [mode, setMode] = useState<'grid' | 'fibonacci'>('grid')
  const [azStep, setAzStep] = useState(30)
  const [elStep, setElStep] = useState(30)
  // #497: grid by angle step (default, unchanged) or by number of points.
  const [gridBy, setGridBy] = useState<'points' | 'steps'>('steps')
  const [nAz, setNAz] = useState(10)
  const [nEl, setNEl] = useState(5)
  const [fibN, setFibN] = useState(50)
  const [imgSize, setImgSize] = useState(512)
  const [algorithm, setAlgorithm] = useState<FraktalBatchAlgorithm>('granulated_2012')
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState({ current: 0, total: 0 })
  const [outcome, setOutcome] = useState<AnalyzeSimulationsOutcome | null>(null)
  const [error, setError] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  // JD472-A-004: abort the poll when the panel unmounts (closing the toggle or
  // navigating away must not leave a 60-minute poll loop running).
  useEffect(() => {
    return () => {
      abortRef.current?.abort()
    }
  }, [])

  const safeInt = (v: number, fb: number, lo: number, hi: number) =>
    Number.isFinite(v) ? Math.min(hi, Math.max(lo, Math.round(v))) : fb

  const run = useCallback(async () => {
    if (running) return
    setRunning(true)
    setError(null)
    setOutcome(null)
    setProgress({ current: 0, total: 0 })
    const controller = new AbortController()
    abortRef.current = controller
    try {
      const config =
        mode === 'fibonacci'
          ? { img_size: safeInt(imgSize, 512, 64, 2048), n: safeInt(fibN, 50, 1, 200) }
          : gridBy === 'points'
            ? {
                // #497: bounded like the backend's parse_points_grid — 181
                // elevations is one point per whole degree over [-90, 90],
                // and finer grids collide on whole-degree filenames.
                img_size: safeInt(imgSize, 512, 64, 2048),
                n_az: safeInt(nAz, 10, 1, GRID_MAX_AZ),
                n_el: safeInt(nEl, 5, 2, GRID_MAX_EL),
              }
            : {
                img_size: safeInt(imgSize, 512, 64, 2048),
                az_step: safeInt(azStep, 30, 1, 360),
                el_step: safeInt(elStep, 30, 1, 360),
              }
      const res = await triggerAnalyzeSimulationProjections(projectId, simulationId, {
        mode,
        config,
        algorithm,
      })
      if (res.job_id) {
        const out = await pollAnalyzeSimulationsStatus(
          res.job_id,
          (_p, current, total) =>
            setProgress({ current, total: total > 0 ? total : (res.total_views ?? 0) }),
          2000,
          60 * 60 * 1000,
          controller.signal
        )
        setOutcome(out)
      } else {
        setOutcome({
          status: 'done',
          batches: res.batches,
          failed_sims: res.failed_sims,
          total_sims: res.total_sims,
          successful_sims: res.successful_sims,
        })
      }
    } catch (err) {
      if (controller.signal.aborted) return
      setError(err instanceof Error ? err.message : 'Analyze projections failed')
    } finally {
      if (!controller.signal.aborted) setRunning(false)
    }
  }, [algorithm, azStep, elStep, gridBy, nAz, nEl, fibN, imgSize, mode, projectId, running, simulationId])

  return (
    <div id="analyze-projections-panel" className="space-y-4" data-testid="analyze-simulation-projections-panel">
      <div className="space-y-1">
        <Label htmlFor="sp-mode" className="text-xs">Projection sampling</Label>
        <Select
          id="sp-mode"
          aria-label="Projection sampling"
          value={mode}
          onChange={(e) => setMode(e.target.value as 'grid' | 'fibonacci')}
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
            <Label htmlFor="sp-grid-by" className="text-xs">Grid definition</Label>
            <Select
              id="sp-grid-by"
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
                <Label htmlFor="sp-n-az" className="text-xs">Azimuth samples (n_az)</Label>
                <Input id="sp-n-az" type="number" min={1} max={GRID_MAX_AZ} value={nAz}
                  onChange={(e) => setNAz(Number(e.target.value))} className="h-8" />
              </div>
              <div className="space-y-1">
                <Label htmlFor="sp-n-el" className="text-xs">Elevation samples (n_el)</Label>
                <Input id="sp-n-el" type="number" min={2} max={GRID_MAX_EL} value={nEl}
                  onChange={(e) => setNEl(Number(e.target.value))} className="h-8" />
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2">
              <div className="space-y-1">
                <Label htmlFor="sp-az" className="text-xs">Az step (°)</Label>
                <Input id="sp-az" type="number" min={1} max={360} value={azStep}
                  onChange={(e) => setAzStep(Number(e.target.value))} className="h-8" />
              </div>
              <div className="space-y-1">
                <Label htmlFor="sp-el" className="text-xs">El step (°)</Label>
                <Input id="sp-el" type="number" min={1} max={360} value={elStep}
                  onChange={(e) => setElStep(Number(e.target.value))} className="h-8" />
              </div>
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-1">
          <Label htmlFor="sp-n" className="text-xs">Number of directions (n)</Label>
          <Input id="sp-n" type="number" min={1} max={200} value={fibN}
            onChange={(e) => setFibN(Number(e.target.value))} className="h-8" />
        </div>
      )}

      <div className="grid grid-cols-2 gap-2">
        <div className="space-y-1">
          <Label htmlFor="sp-size" className="text-xs">Image size (px)</Label>
          <Input id="sp-size" type="number" min={64} max={2048} value={imgSize}
            onChange={(e) => setImgSize(Number(e.target.value))} className="h-8" />
        </div>
        <div className="space-y-1">
          <Label htmlFor="sp-algo" className="text-xs">Algorithm</Label>
          <Select id="sp-algo" aria-label="Algorithm" value={algorithm}
            onChange={(e) => setAlgorithm(e.target.value as FraktalBatchAlgorithm)}
            options={ALGORITHM_OPTIONS} />
        </div>
      </div>

      {running && (
        <div className="space-y-2" data-testid="analyze-sim-projections-progress">
          <Progress value={progress.total > 0 ? (progress.current / progress.total) * 100 : 0} />
          <p className="text-sm text-muted-foreground">
            Analyzing view {progress.current} of {progress.total}
          </p>
        </div>
      )}

      {error && <Callout tone="danger" title={error} />}

      {outcome && (
        <div className="space-y-2" data-testid="analyze-sim-projections-outcome">
          <Callout tone="success" title="Batch created" />
          <ul className="space-y-1 text-sm">
            {(outcome.batches ?? []).map((b) =>
              b.batch_id ? (
                <li key={b.batch_id}>
                  <Link href={`/projects/${projectId}/fraktal/batch/${b.batch_id}`} className="underline">
                    Batch {b.batch_id}
                  </Link>{' '}
                  <span className="text-muted-foreground">({b.n_images} images)</span>
                </li>
              ) : null
            )}
          </ul>
          {(outcome.failed_sims ?? []).length > 0 && (
            <Callout tone="warning" title="Some projections failed" />
          )}
        </div>
      )}

      <Button onClick={run} disabled={running} className="w-full">
        {running ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Play className="h-4 w-4 mr-2" />}
        Run analysis
      </Button>
    </div>
  )
}
