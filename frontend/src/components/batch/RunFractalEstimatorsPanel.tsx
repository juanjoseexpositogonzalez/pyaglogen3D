/**
 * RunFractalEstimatorsPanel — compute a study's 3D fractal estimators after
 * the fact (#511): pick the estimators and `force`, run, follow an
 * asynchronous run to its end (or cancel it), then refresh the study's
 * results and distributions. A run already in flight when the panel mounts
 * (another tab, a reload) is picked up again with its progress and Cancel;
 * polling stops when the panel unmounts.
 */
import { useEffect, useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'

import { pollFractalEstimatorsJobStatus, studiesApi } from '@/lib/api'
import {
  FRACTAL_ESTIMATORS,
  orderedEstimators,
  type FractalEstimatorName,
} from '@/lib/fractalEstimators'
import type { FractalEstimatorsJobStatus } from '@/lib/types'
import { Button } from '@/components/ui/button'

export interface RunFractalEstimatorsPanelProps {
  projectId: string
  studyId: string
  /** Poll interval for an asynchronous run (tests shorten it). */
  pollIntervalMs?: number
}

function summaryLine(counts: { processed?: number; skipped?: number; failed?: number }): string {
  return `${counts.processed ?? 0} processed, ${counts.skipped ?? 0} skipped (already done), ${counts.failed ?? 0} failed`
}

export function RunFractalEstimatorsPanel({
  projectId,
  studyId,
  pollIntervalMs,
}: RunFractalEstimatorsPanelProps) {
  const queryClient = useQueryClient()
  const [selected, setSelected] = useState<Set<FractalEstimatorName>>(new Set())
  const [force, setForce] = useState(false)
  const [progress, setProgress] = useState<FractalEstimatorsJobStatus | null>(null)
  // The asynchronous run being followed, from its 202 until it ends.
  const [asyncRun, setAsyncRun] = useState<{ taskId: string; total: number } | null>(null)
  const [outcome, setOutcome] = useState<string | null>(null)

  const toggle = (name: FractalEstimatorName) =>
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(name)) next.delete(name)
      else next.add(name)
      return next
    })

  // Aborted on unmount so a run's polling never outlives the panel.
  const abortRef = useRef<AbortController>(new AbortController())

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['study-results', projectId, studyId] })
    void queryClient.invalidateQueries({
      queryKey: ['study-fractal-analysis', projectId, studyId],
    })
  }

  const run = useMutation({
    mutationFn: async (resume?: { taskId: string; total: number }): Promise<string> => {
      setOutcome(null)
      setProgress(null)
      let followed = resume
      if (!followed) {
        const result = await studiesApi.runFractalEstimators(projectId, studyId, {
          estimators: orderedEstimators(selected),
          force,
        })
        if (!('task_id' in result)) {
          return summaryLine(result.results)
        }
        followed = { taskId: result.task_id, total: result.total }
      }
      setAsyncRun(followed)
      const final = await pollFractalEstimatorsJobStatus(projectId, studyId, followed.taskId, {
        intervalMs: pollIntervalMs,
        onProgress: setProgress,
        signal: abortRef.current.signal,
      })
      if (final.status === 'failed') {
        throw new Error(final.error ?? 'Fractal-estimators run failed')
      }
      if (final.status === 'cancelled') {
        return 'Run cancelled'
      }
      return summaryLine(final)
    },
    onSuccess: (line) => {
      setOutcome(line)
      setProgress(null)
      setAsyncRun(null)
      refresh()
    },
    onError: () => {
      setProgress(null)
      setAsyncRun(null)
      // A failed run may have stored blocks for some simulations already.
      refresh()
    },
  })

  // Pick up a run already in flight for this study (started elsewhere or
  // before a reload); a study without one answers 404, which is fine.
  useEffect(() => {
    const controller = new AbortController()
    abortRef.current = controller
    studiesApi
      .fractalEstimatorsJobStatus(projectId, studyId)
      .then((status) => {
        if (!controller.signal.aborted && status.status === 'processing' && status.task_id) {
          run.mutate({ taskId: status.task_id, total: status.total })
        }
      })
      .catch(() => undefined)
    return () => controller.abort()
    // Mount-only: `run` is stable enough for this one-off pickup.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, studyId])

  const cancel = useMutation({
    mutationFn: () => studiesApi.cancelFractalEstimators(projectId, studyId),
  })

  const inFlight = run.isPending && asyncRun !== null

  return (
    <fieldset className="rounded border p-3 space-y-2" data-testid="run-fe-panel">
      <legend className="px-1 text-sm font-medium">Fractal estimators (after the fact)</legend>
      <div className="flex flex-wrap gap-3">
        {FRACTAL_ESTIMATORS.map((estimator) => (
          <label key={estimator.name} className="flex items-center gap-1 text-sm">
            <input
              type="checkbox"
              checked={selected.has(estimator.name)}
              onChange={() => toggle(estimator.name)}
              disabled={run.isPending}
            />
            {estimator.label}
          </label>
        ))}
      </div>
      <label className="flex items-center gap-1 text-sm">
        <input
          type="checkbox"
          checked={force}
          onChange={(e) => setForce(e.target.checked)}
          disabled={run.isPending}
        />
        Recompute stored estimators (force)
      </label>
      <div className="flex items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          data-testid="run-fe"
          onClick={() => run.mutate(undefined)}
          disabled={run.isPending || selected.size === 0}
        >
          {run.isPending ? 'Running…' : 'Run fractal estimators'}
        </Button>
        {inFlight && (
          <>
            <span className="text-xs text-muted-foreground">
              {progress?.current ?? 0} / {progress?.total ?? asyncRun.total}
            </span>
            <Button
              variant="outline"
              size="sm"
              data-testid="cancel-fe"
              onClick={() => cancel.mutate()}
              disabled={cancel.isPending}
            >
              Cancel
            </Button>
          </>
        )}
        {outcome && !run.isPending && (
          <span className="text-xs text-muted-foreground" data-testid="run-fe-outcome">
            {outcome}
          </span>
        )}
        {(run.isError || cancel.isError) && (
          <span className="text-xs text-destructive" data-testid="run-fe-error">
            {(run.error ?? cancel.error) instanceof Error
              ? (run.error ?? cancel.error)!.message
              : 'Fractal-estimators run failed'}
          </span>
        )}
      </div>
    </fieldset>
  )
}
