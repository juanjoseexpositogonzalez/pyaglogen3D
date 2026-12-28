'use client'

import { useEffect, useMemo, useRef, useState } from 'react'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { Slider } from '@/components/ui/slider'
import { Progress } from '@/components/ui/progress'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Download, Image as ImageIcon, Loader2, Camera } from 'lucide-react'
import { useViewerCamera } from '@/stores/viewerStore'
import type { ExportProjectionsPayload } from '@/lib/api'
import {
  GRID_CAP_MESSAGE,
  GRID_MAX_AZ,
  GRID_MAX_EL,
  validatePointsGrid,
} from '@/lib/projection-grid'

export interface ProjectionParams {
  azimuth: number
  elevation: number
  format: 'png' | 'svg'
}

/**
 * Legacy batch sweep parameters — preserved unchanged for backcompat (R3).
 * The new mode-aware payload is {@link ExportProjectionsPayload}.
 */
export interface BatchParams {
  azimuth_start: number
  azimuth_end: number
  azimuth_step: number
  elevation_start: number
  elevation_end: number
  elevation_step: number
  format: 'png' | 'svg'
}

export type ProjectionMode = 'grid' | 'fibonacci' | 'legacy'

export interface ExportProgress {
  progress: number // 0..1
  current: number
  total: number
}

/**
 * Shape of the mode-change notification sent to the parent.
 * Keeps the raw control values so the parent can derive grid directions.
 */
export type ModeChangeConfig =
  | { n_az: number; n_el: number }      // grid
  | { n: number }                        // fibonacci
  | { az_step: number; el_step: number } // legacy

interface ProjectionControlsProps {
  onPreview: (params: ProjectionParams) => void
  /** Legacy batch download (kept for backward compat with existing callers). */
  onDownloadBatch?: (params: BatchParams) => void
  /**
   * New mode-aware export. Prefer this over ``onDownloadBatch``; the
   * component will call it for all three modes (grid / fibonacci / legacy).
   * If omitted, the Legacy tab falls back to ``onDownloadBatch``.
   */
  onExport?: (
    payload: ExportProjectionsPayload,
    onProgress?: (p: ExportProgress) => void
  ) => void | Promise<void>
  /**
   * Notifies the parent whenever the sampling mode or its config changes,
   * so the page can compute grid directions for the hemisphere viz.
   */
  onModeChange?: (mode: ProjectionMode, config: ModeChangeConfig) => void
  isLoading?: boolean
  isBatchLoading?: boolean
}

/**
 * Preview-count formulas per the contract (spec R1 / R2):
 * - Grid: `n_az * (n_el - 2) + 2` — `n_el` includes BOTH poles, dedup'd.
 * - Fibonacci: exactly `n` uniform projections on a golden-angle lattice.
 * - Legacy: `floor((end-start)/step)+1` per axis, multiplied.
 *
 * Exported so tests can assert directly against the same formula the UI
 * renders — no drift between "what we show" and "what we compute".
 */
export function computeGridCount(n_az: number, n_el: number): number {
  if (!Number.isFinite(n_az) || !Number.isFinite(n_el)) return 0
  if (n_az < 1 || n_el < 2) return 0
  return n_az * (n_el - 2) + 2
}



/**
 * Direction count for the angle-step form of grid (#497). Mirrors the backend
 * loop exactly — az from 0 while < 360, el from -90 while <= 90 — so the
 * preview cannot drift from what the server renders.
 */
export function computeStepGridCount(az_step: number, el_step: number): number {
  if (!Number.isFinite(az_step) || !Number.isFinite(el_step)) return 0
  if (az_step < 1 || el_step < 1) return 0
  let nAz = 0
  for (let az = 0; az < 360; az += az_step) nAz += 1
  let nEl = 0
  for (let el = -90; el <= 90; el += el_step) nEl += 1
  return nAz * nEl
}

/** How the grid mode is specified: by number of points or by angle step. */
export type GridDefinition = 'points' | 'steps'

export function ProjectionControls({
  onPreview,
  onDownloadBatch,
  onExport,
  onModeChange,
  isLoading,
  isBatchLoading,
}: ProjectionControlsProps) {
  const { azimuth: cameraAzimuth, elevation: cameraElevation } = useViewerCamera()
  const [azimuth, setAzimuth] = useState(45)
  const [elevation, setElevation] = useState(30)
  const [format, setFormat] = useState<'png' | 'svg'>('png')

  // Mode selector — grid is the new default (R1).
  const [mode, setMode] = useState<ProjectionMode>('grid')

  // Grid inputs
  const [nAz, setNAz] = useState(10)
  const [nEl, setNEl] = useState(5)
  // #497: how the grid is specified — defaults to points (unchanged).
  const [gridBy, setGridBy] = useState<GridDefinition>('points')

  // Fibonacci input
  const [nFib, setNFib] = useState(50)

  // Shared
  const [imgSize, setImgSize] = useState(512)

  // Legacy inputs (unchanged from prior version)
  const [azStart, setAzStart] = useState(0)
  const [azEnd, setAzEnd] = useState(150)
  const [azStep, setAzStep] = useState(30)
  const [elStart, setElStart] = useState(0)
  const [elEnd, setElEnd] = useState(90)
  const [elStep, setElStep] = useState(30)

  // Async progress state (only set when the backend dispatches to Celery)
  const [progress, setProgress] = useState<ExportProgress | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  // Notify parent of mode + config so it can compute grid directions
  /*
    #480: the notification is keyed to the mode and its config — NEVER to the
    callback's identity.

    Depending on `onModeChange` meant that a parent which builds the handler
    inline (the simulation page did, and any component does unless it
    remembers to memoize) re-ran this effect on every render; the effect
    called back, the parent stored the report as fresh objects, the parent
    re-rendered, and the effect ran again. An unbounded render loop with no
    error: React only warns about it in a development build.

    What it cost in production: the loop handed Plotly a new layout/config on
    every pass, so the chart redrew forever (~33k DOM mutations/s, 48% CPU).
    Those redraws chain on promises, and a microtask chain that never yields
    starves the macrotask queue — where React 18 schedules transitions. Every
    App Router navigation on that page silently stopped committing: clicks did
    nothing, and the page read as frozen.

    The ref keeps the latest callback without making it a trigger, so a
    non-memoized parent is no longer a trap.
  */
  const onModeChangeRef = useRef(onModeChange)
  useEffect(() => {
    onModeChangeRef.current = onModeChange
  })

  useEffect(() => {
    const notify = onModeChangeRef.current
    if (!notify) return
    if (mode === 'grid') {
      notify(
        mode,
        gridBy === 'points'
          ? { n_az: Math.round(nAz), n_el: Math.round(nEl) }
          : { az_step: azStep, el_step: elStep },
      )
    } else if (mode === 'fibonacci') {
      notify(mode, { n: nFib })
    } else {
      notify(mode, { az_step: azStep, el_step: elStep })
    }
  }, [mode, gridBy, nAz, nEl, nFib, azStep, elStep])

  const handleProjectCurrentView = () => {
    setAzimuth(cameraAzimuth)
    setElevation(cameraElevation)
    onPreview({ azimuth: cameraAzimuth, elevation: cameraElevation, format })
  }

  const handlePreview = () => {
    onPreview({ azimuth, elevation, format })
  }

  // Legacy count formula — preserved verbatim from prior version.
  const legacyAzSteps =
    azStep > 0 ? Math.floor((azEnd - azStart) / azStep) + 1 : 0
  const legacyElSteps =
    elStep > 0 ? Math.floor((elEnd - elStart) / elStep) + 1 : 0
  const legacyTotal = Math.max(0, legacyAzSteps * legacyElSteps)

  // #497: the form sends whole numbers (the backend rejects non-integers), so
  // what the user typed is rounded before it is validated and before it is
  // sent — the preview and the payload then agree on the same grid.
  const points = validatePointsGrid(nAz, nEl)
  const nAzRounded = points.n_az
  const nElRounded = points.n_el
  const pointsInvalid = points.invalid
  const stepsInvalid =
    !(azStep >= 1 && azStep <= 360) || !(elStep >= 1 && elStep <= 360)
  const gridInvalid = gridBy === 'points' ? pointsInvalid : stepsInvalid
  const gridCount =
    gridBy === 'points'
      ? computeGridCount(nAzRounded, nElRounded)
      : computeStepGridCount(azStep, elStep)

  // Out-of-range counts get their own message: n_el<2 already has one, and a
  // cap violation is a different mistake with a different fix.
  const pointsRangeError = points.overCap ? GRID_CAP_MESSAGE : null

  const fibInvalid = nFib < 1 || nFib > 10000

  // Client-side validation for legacy mode — mirrors the backend contract
  // ([0,360] az, [-90,90] el, positive steps, end >= start). Surfaces the
  // first violation as a human-readable message so users see it before the
  // backend 400s. Null when inputs are valid.
  const legacyValidationError = useMemo<string | null>(() => {
    if (azStart < 0 || azStart > 360)
      return 'Azimuth start must be between 0° and 360°'
    if (azEnd < 0 || azEnd > 360)
      return 'Azimuth end must be between 0° and 360°'
    if (azStep <= 0) return 'Azimuth step must be positive'
    if (elStart < -90 || elStart > 90)
      return 'Elevation start must be between -90° and 90°'
    if (elEnd < -90 || elEnd > 90)
      return 'Elevation end must be between -90° and 90°'
    if (elStep <= 0) return 'Elevation step must be positive'
    if (azEnd < azStart) return 'Azimuth end must be ≥ azimuth start'
    if (elEnd < elStart) return 'Elevation end must be ≥ elevation start'
    return null
  }, [azStart, azEnd, azStep, elStart, elEnd, elStep])

  const totalProjections =
    mode === 'grid'
      ? gridCount
      : mode === 'fibonacci'
        ? nFib
        : legacyTotal

  const canSubmit =
    !isSubmitting &&
    !isBatchLoading &&
    (mode === 'grid'
      ? !gridInvalid
      : mode === 'fibonacci'
        ? !fibInvalid
        : legacyTotal > 0 && legacyValidationError === null)

  const handleExport = async () => {
    setProgress(null)
    setIsSubmitting(true)
    try {
      if (mode === 'grid') {
        const payload: ExportProjectionsPayload =
          gridBy === 'points'
            ? {
                mode: 'grid',
                n_az: nAzRounded,
                n_el: nElRounded,
                img_size: imgSize,
                format,
              }
            : {
                mode: 'grid',
                az_step: azStep,
                el_step: elStep,
                img_size: imgSize,
                format,
              }
        if (onExport) {
          await onExport(payload, setProgress)
        }
      } else if (mode === 'fibonacci') {
        const payload: ExportProjectionsPayload = {
          mode: 'fibonacci',
          n: nFib,
          img_size: imgSize,
          format,
        }
        if (onExport) {
          await onExport(payload, setProgress)
        }
      } else {
        // Legacy — prefer onExport with mode=legacy when available, else
        // fall back to the classic onDownloadBatch callback so existing
        // consumers keep working.
        const legacyPayload: ExportProjectionsPayload = {
          mode: 'legacy',
          azimuth_start: azStart,
          azimuth_end: azEnd,
          azimuth_step: azStep,
          elevation_start: elStart,
          elevation_end: elEnd,
          elevation_step: elStep,
          format,
        }
        if (onExport) {
          await onExport(legacyPayload, setProgress)
        } else if (onDownloadBatch) {
          onDownloadBatch({
            azimuth_start: azStart,
            azimuth_end: azEnd,
            azimuth_step: azStep,
            elevation_start: elStart,
            elevation_end: elEnd,
            elevation_step: elStep,
            format,
          })
        }
      }
    } finally {
      setIsSubmitting(false)
      // Keep the progress bar visible on completion for a beat so the user
      // sees 100%; parent re-render or next submit resets it.
    }
  }

  const submitDisabled = !canSubmit

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-lg">2D Projection</CardTitle>
      </CardHeader>
      <CardContent className="space-y-6">
        {/* Preview Controls (unchanged) */}
        <div className="space-y-4">
          <h4 className="font-medium text-sm">Preview Single Projection</h4>

          <div className="space-y-2">
            <Label>Azimuth: {azimuth}°</Label>
            <Slider
              min={0}
              max={360}
              step={5}
              value={[azimuth]}
              onValueChange={([v]) => setAzimuth(v)}
            />
          </div>

          <div className="space-y-2">
            <Label>Elevation: {elevation}°</Label>
            <Slider
              min={-90}
              max={90}
              step={5}
              value={[elevation]}
              onValueChange={([v]) => setElevation(v)}
            />
          </div>

          <div className="flex gap-2">
            <Button
              variant={format === 'png' ? 'default' : 'outline'}
              size="sm"
              onClick={() => setFormat('png')}
            >
              PNG
            </Button>
            <Button
              variant={format === 'svg' ? 'default' : 'outline'}
              size="sm"
              onClick={() => setFormat('svg')}
            >
              SVG
            </Button>
          </div>

          <div className="flex gap-2">
            <Button onClick={handlePreview} disabled={isLoading} className="flex-1">
              {isLoading ? (
                <Loader2 className="h-4 w-4 mr-2 animate-spin" />
              ) : (
                <ImageIcon className="h-4 w-4 mr-2" />
              )}
              Preview
            </Button>
            <Button
              onClick={handleProjectCurrentView}
              disabled={isLoading}
              variant="outline"
              className="flex-1"
              title={`Project current 3D view (Az: ${cameraAzimuth}°, El: ${cameraElevation}°)`}
            >
              {isLoading ? (
                <Loader2 className="h-4 w-4 mr-2 animate-spin" />
              ) : (
                <Camera className="h-4 w-4 mr-2" />
              )}
              3D View
            </Button>
          </div>
        </div>

        <hr className="border-border" />

        {/* Batch / Export Controls */}
        <div className="space-y-4">
          <h4 className="font-medium text-sm">Batch Download</h4>

          {/* Mode selector */}
          <div className="space-y-1">
            <Label htmlFor="projection-mode" className="text-xs">
              Sampling mode
            </Label>
            <Select
              id="projection-mode"
              aria-label="Sampling mode"
              value={mode}
              onChange={(e) => {
                setMode(e.target.value as ProjectionMode)
                setProgress(null)
              }}
              options={[
                { value: 'grid', label: 'Grid (Az × El)' },
                { value: 'fibonacci', label: 'Fibonacci lattice (uniform)' },
                { value: 'legacy', label: 'Legacy (manual sweep)' },
              ]}
            />
          </div>

          {/* Grid inputs */}
          {mode === 'grid' && (
            <div className="space-y-3">
              {/* #497: choose how the grid is specified */}
              <div className="space-y-1">
                <Label htmlFor="grid-by" className="text-xs">
                  Grid definition
                </Label>
                <Select
                  id="grid-by"
                  aria-label="Grid definition"
                  value={gridBy}
                  onChange={(e) =>
                    setGridBy(e.target.value as GridDefinition)
                  }
                  options={[
                    { value: 'points', label: 'Number of points (n_az × n_el)' },
                    { value: 'steps', label: 'Angle step (az_step / el_step)' },
                  ]}
                />
              </div>
              {gridBy === 'points' ? (
                <>
                  <div className="grid grid-cols-2 gap-2">
                    <div className="space-y-1">
                      <Label htmlFor="grid-n-az" className="text-xs">
                        Azimuth samples (n_az)
                      </Label>
                      <Input
                        id="grid-n-az"
                        type="number"
                        min={1}
                        max={GRID_MAX_AZ}
                        value={nAz}
                        onChange={(e) => setNAz(Number(e.target.value))}
                        className="h-8"
                        aria-invalid={nAzRounded > GRID_MAX_AZ}
                      />
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="grid-n-el" className="text-xs">
                        Elevation samples (n_el)
                      </Label>
                      <Input
                        id="grid-n-el"
                        type="number"
                        min={2}
                        max={GRID_MAX_EL}
                        value={nEl}
                        onChange={(e) => setNEl(Number(e.target.value))}
                        className="h-8"
                        aria-invalid={nElRounded < 2 || nElRounded > GRID_MAX_EL}
                      />
                    </div>
                  </div>
                  {nElRounded < 2 && (
                    <p
                      className="text-xs text-destructive"
                      data-testid="grid-n-el-error"
                    >
                      n_el must be at least 2 (both poles required)
                    </p>
                  )}
                  {pointsRangeError && (
                    <p
                      className="text-xs text-destructive"
                      data-testid="grid-points-error"
                    >
                      {pointsRangeError}
                    </p>
                  )}
                </>
              ) : (
                <>
                  <div className="grid grid-cols-2 gap-2">
                    <div className="space-y-1">
                      <Label htmlFor="grid-az-step" className="text-xs">
                        Azimuth step (°)
                      </Label>
                      <Input
                        id="grid-az-step"
                        type="number"
                        min={1}
                        max={360}
                        value={azStep}
                        onChange={(e) => setAzStep(Number(e.target.value))}
                        className="h-8"
                        aria-invalid={stepsInvalid}
                      />
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="grid-el-step" className="text-xs">
                        Elevation step (°)
                      </Label>
                      <Input
                        id="grid-el-step"
                        type="number"
                        min={1}
                        max={360}
                        value={elStep}
                        onChange={(e) => setElStep(Number(e.target.value))}
                        className="h-8"
                        aria-invalid={stepsInvalid}
                      />
                    </div>
                  </div>
                  {stepsInvalid && (
                    <p
                      className="text-xs text-destructive"
                      data-testid="grid-steps-error"
                    >
                      Steps must be between 1° and 360°
                    </p>
                  )}
                </>
              )}
            </div>
          )}

          {/* Fibonacci inputs */}
          {mode === 'fibonacci' && (
            <div className="space-y-3">
              <div className="space-y-1">
                <Label htmlFor="fib-n" className="text-xs">
                  Number of directions (n)
                </Label>
                <Input
                  id="fib-n"
                  type="number"
                  min={1}
                  max={10000}
                  value={nFib}
                  onChange={(e) => setNFib(Number(e.target.value))}
                  className="h-8"
                  aria-invalid={fibInvalid}
                />
              </div>
              {fibInvalid && (
                <p
                  className="text-xs text-destructive"
                  data-testid="fib-n-error"
                >
                  n must be between 1 and 10000
                </p>
              )}
            </div>
          )}

          {/* Legacy inputs — preserved verbatim (now with min/max guardrails) */}
          {mode === 'legacy' && (
            <>
              <Alert variant="default" className="mb-3">
                <AlertDescription className="text-xs">
                  Legacy mode kept for backwards compatibility. For new
                  exports, consider <strong>Grid</strong> (automatic pole
                  deduplication) or <strong>Fibonacci</strong> (uniform
                  spherical sampling).
                </AlertDescription>
              </Alert>

              <div className="grid grid-cols-3 gap-2">
                <div className="space-y-1">
                  <Label htmlFor="legacy-az-start" className="text-xs">
                    Az Start
                  </Label>
                  <Input
                    id="legacy-az-start"
                    type="number"
                    min={0}
                    max={360}
                    step={1}
                    value={azStart}
                    onChange={(e) => setAzStart(Number(e.target.value))}
                    className="h-8"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="legacy-az-end" className="text-xs">
                    Az End
                  </Label>
                  <Input
                    id="legacy-az-end"
                    type="number"
                    min={0}
                    max={360}
                    step={1}
                    value={azEnd}
                    onChange={(e) => setAzEnd(Number(e.target.value))}
                    className="h-8"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="legacy-az-step" className="text-xs">
                    Az Step
                  </Label>
                  <Input
                    id="legacy-az-step"
                    type="number"
                    min={1}
                    max={360}
                    step={1}
                    value={azStep}
                    onChange={(e) => setAzStep(Number(e.target.value))}
                    className="h-8"
                  />
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2">
                <div className="space-y-1">
                  <Label htmlFor="legacy-el-start" className="text-xs">
                    El Start
                  </Label>
                  <Input
                    id="legacy-el-start"
                    type="number"
                    min={-90}
                    max={90}
                    step={1}
                    value={elStart}
                    onChange={(e) => setElStart(Number(e.target.value))}
                    className="h-8"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="legacy-el-end" className="text-xs">
                    El End
                  </Label>
                  <Input
                    id="legacy-el-end"
                    type="number"
                    min={-90}
                    max={90}
                    step={1}
                    value={elEnd}
                    onChange={(e) => setElEnd(Number(e.target.value))}
                    className="h-8"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="legacy-el-step" className="text-xs">
                    El Step
                  </Label>
                  <Input
                    id="legacy-el-step"
                    type="number"
                    min={1}
                    max={180}
                    step={1}
                    value={elStep}
                    onChange={(e) => setElStep(Number(e.target.value))}
                    className="h-8"
                  />
                </div>
              </div>

              {legacyValidationError && (
                <p
                  className="text-sm text-destructive"
                  data-testid="legacy-validation-error"
                >
                  {legacyValidationError}
                </p>
              )}
            </>
          )}

          {/* Image size knob — relevant for grid + fibonacci */}
          {mode !== 'legacy' && (
            <div className="space-y-1">
              <Label htmlFor="img-size" className="text-xs">
                Image size (px)
              </Label>
              <Input
                id="img-size"
                type="number"
                min={64}
                max={4096}
                value={imgSize}
                onChange={(e) => setImgSize(Number(e.target.value))}
                className="h-8"
              />
            </div>
          )}

          {/* Preview count */}
          <p
            className="text-xs text-muted-foreground"
            data-testid="projection-count-preview"
          >
            {mode === 'grid' && `Will generate ${gridCount} projections`}
            {mode === 'fibonacci' && `Will generate ${nFib} uniform projections`}
            {mode === 'legacy' &&
              `${totalProjections} projections will be generated`}
          </p>

          {/* Async progress bar */}
          {progress && (
            <div className="space-y-1" data-testid="export-progress">
              <Progress value={Math.round(progress.progress * 100)} />
              <p className="text-xs text-muted-foreground">
                {progress.current} / {progress.total} rendered (
                {Math.round(progress.progress * 100)}%)
              </p>
            </div>
          )}

          <Button
            onClick={handleExport}
            disabled={submitDisabled}
            variant="outline"
            className="w-full"
          >
            {isSubmitting || isBatchLoading ? (
              <Loader2 className="h-4 w-4 mr-2 animate-spin" />
            ) : (
              <Download className="h-4 w-4 mr-2" />
            )}
            Download ZIP
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
