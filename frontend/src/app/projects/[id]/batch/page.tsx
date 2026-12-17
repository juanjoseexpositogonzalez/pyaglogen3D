'use client'

import { useState } from 'react'
import Link from 'next/link'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useProject } from '@/hooks/useProjects'
import { studiesApi, pollBoxCountingJobStatus, ApiError } from '@/lib/api'
import { PageHeader } from '@/components/kit/PageHeader'
import { Panel } from '@/components/kit/Panel'
import { BatchSimulationForm, BatchResultsTable, BatchProjectionExportPanel } from '@/components/batch'
import { AnalyzeSimulationsPanel } from '@/components/fraktal/AnalyzeSimulationsPanel'
import { SinteringWarning } from '@/components/batch/SinteringWarning'
import {
  RELAUNCH_REFUSAL_MESSAGE,
  relaunchPayloadFor,
  studyMayHaveRunWithoutSintering,
} from '@/lib/sinteringWarning'
import type { SinteringConfig } from '@/lib/sinteringShape'
import { FractalAnalysisTab } from '@/components/batch/FractalAnalysisTab'
import { LoadingScreen } from '@/components/common/LoadingSpinner'
import { simulationLabel } from '@/lib/projectionLabel'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { formatApiError } from '@/lib/formatApiError'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { AlertTriangle, ArrowLeft, Plus, Trash2 } from 'lucide-react'
import type { CreateParametricStudyInput, ParametricStudyResults } from '@/lib/types'

export default function BatchSimulationsPage({
  params,
}: {
  params: { id: string }
}) {
  const { id } = params
  const queryClient = useQueryClient()
  const { data: project } = useProject(id)
  const [showForm, setShowForm] = useState(false)
  const [selectedStudyId, setSelectedStudyId] = useState<string | null>(null)
  const [isExporting, setIsExporting] = useState(false)
  const [isRunningBoxCounting, setIsRunningBoxCounting] = useState(false)
  // #379 (JD-A-002 of ledger dc421b69): the cancel targets THIS captured
  // context — the study that dispatched the async run and its task id — never
  // whatever study the list happens to select while the run polls. `null`
  // outside an async run, which also keeps the Cancel control off the
  // synchronous path (JD-A-001/JD-B-001: <=30 sims reserve no durable claim,
  // so there is nothing to cancel).
  const [asyncBcRun, setAsyncBcRun] = useState<{
    studyId: string
    taskId: string
  } | null>(null)
  // #379: a cancel is in flight (distinct from the run being cancellable,
  // which the async context above expresses).
  const [isCancellingBoxCounting, setIsCancellingBoxCounting] = useState(false)
  const [deleteConfirm, setDeleteConfirm] = useState<string | null>(null)
  // Dedicated Fractal Analysis tab (P3, spec R7) — additive to the existing Results view.
  const [activeTab, setActiveTab] = useState<'results' | 'fractal'>('results')
  // A refused creation used to be an invisible dead button: the mutation had
  // no onError and the API threw the field name away, so the page showed
  // nothing at all (#115, point 6).
  const [createError, setCreateError] = useState<string | null>(null)
  // Two identical refusals set the same string, React bails out, and an
  // `aria-live` region says nothing when neither its insertion nor its content
  // changes. Someone who clicks again because "nothing happened" is exactly the
  // person this banner exists for, so each refusal gets a new key.
  const [createErrorAttempt, setCreateErrorAttempt] = useState(0)

  // Fetch studies list (polls while any study has running simulations)
  const { data: studiesData, isLoading: isLoadingStudies } = useQuery({
    queryKey: ['studies', id],
    queryFn: () => studiesApi.list(id),
    refetchInterval: (query) => {
      const data = query.state.data
      // Poll if any study has running simulations (completed < total)
      const hasRunning = data?.results?.some(
        (s) => s.completed_simulations < s.total_simulations
      )
      return hasRunning ? 3000 : false
    },
  })

  // Fetch selected study results
  const { data: studyResults, refetch: refetchResults } = useQuery({
    queryKey: ['study-results', id, selectedStudyId],
    queryFn: () => studiesApi.getResults(id, selectedStudyId!),
    enabled: !!selectedStudyId,
    refetchInterval: (query) => {
      const data = query.state.data as ParametricStudyResults | undefined
      if (data && data.progress.running > 0) {
        return 3000 // Poll every 3 seconds while running
      }
      return false
    },
  })

  // Create study mutation
  const createStudy = useMutation({
    mutationFn: (data: CreateParametricStudyInput) => studiesApi.create(id, data),
    onSuccess: (newStudy) => {
      setCreateError(null)
      queryClient.invalidateQueries({ queryKey: ['studies', id] })
      setShowForm(false)
      setSelectedStudyId(newStudy.id)
    },
    onError: (error: unknown) => {
      setCreateError(formatApiError(error))
      setCreateErrorAttempt((attempt) => attempt + 1)
    },
  })

  // Delete study mutation
  const deleteStudy = useMutation({
    mutationFn: (studyId: string) => studiesApi.delete(id, studyId),
    onSuccess: (_, deletedId) => {
      queryClient.invalidateQueries({ queryKey: ['studies', id] })
      if (selectedStudyId === deletedId) {
        setSelectedStudyId(null)
      }
      setDeleteConfirm(null)
    },
  })

  const handleExport = async () => {
    if (!selectedStudyId) return
    setIsExporting(true)
    try {
      const blob = await studiesApi.exportCsv(id, selectedStudyId)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `${selectedStudyId}_results.csv`
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      URL.revokeObjectURL(url)
    } catch (err) {
      console.error('Failed to export:', err)
    } finally {
      setIsExporting(false)
    }
  }

  const handleRunBoxCounting = async () => {
    if (!selectedStudyId) return
    setIsRunningBoxCounting(true)
    try {
      const result = await studiesApi.runBoxCounting(id, selectedStudyId, {
        points_per_sphere: 100,
        precision: 18,
      })
      // Dual response (R3): ≤30 sims return the sync summary; >30 return 202
      // {task_id, total} and the job must be polled to completion.
      if ('task_id' in result) {
        console.log(
          `Box-counting dispatched async (${result.total} sims), polling task ${result.task_id}`,
        )
        // The context is captured BEFORE the poll: the cancel that ends
        // this loop must target this study and this task id, whatever the
        // study list selects later (#379, JD-A-002).
        setAsyncBcRun({ studyId: selectedStudyId, taskId: result.task_id })
        const final = await pollBoxCountingJobStatus(id, selectedStudyId, result.task_id, {
          onProgress: (s) =>
            console.log(`Box-counting job: ${s.current}/${s.total} (${Math.round(s.progress * 100)}%)`),
          // This call site wires the cancel: the retired id's 404 is the
          // confirmation here (and only here — see the option's contract).
          mapNotFoundToCancelled: true,
        })
        // #379: a cancel resolves the poll as `cancelled` — the 404 the
        // retired id answers with is the confirmation, so the loop has
        // already terminated by the time we get here. Stopping quietly is
        // the honest rendering: the user asked for exactly this.
        if (final.status === 'cancelled') {
          console.log('Box-counting job cancelled by user')
        } else if (final.status === 'failed') {
          console.error('Box-counting job failed:', final.error)
        }
      } else {
        console.log('Box-counting result:', result)
      }
      // Refresh results to show new BC Df values (also after a cancel:
      // a running claim may have processed part of the work before the
      // revoke landed, and those results are real)
      refetchResults()
    } catch (err) {
      console.error('Failed to run box-counting:', err)
    } finally {
      setIsRunningBoxCounting(false)
      setAsyncBcRun(null)
    }
  }

  /**
   * #379: cancel the in-flight async box-counting run THIS page dispatched.
   * The endpoint retires the durable claim and defers the revoke; the
   * polling loop above then sees the retired id 404 (opt-in mapping) and
   * resolves as `cancelled` on its own — this handler never touches the
   * loop, and it posts to the captured context, never the current selection
   * (JD-A-002: switching studies mid-poll must not retarget the cancel).
   */
  const handleCancelBoxCounting = async () => {
    if (!asyncBcRun) return
    const { studyId } = asyncBcRun
    setIsCancellingBoxCounting(true)
    try {
      await studiesApi.cancelBoxCounting(id, studyId)
      console.log('Box-counting cancel accepted')
    } catch (err) {
      // A 409 is the endpoint's honest "nothing to cancel" — the run
      // finished between the click and the request. The polling loop will
      // report the real terminal state, so this is not a failure to show
      // (JD-B-003: log it as information, distinct from real errors).
      if (err instanceof ApiError && err.status === 409) {
        console.log('Nothing to cancel — the run may have finished already')
      } else {
        console.error('Failed to cancel box-counting:', err)
      }
    } finally {
      setIsCancellingBoxCounting(false)
    }
  }

  if (isLoadingStudies) {
    // The shell provides the frame and the padding since #226: this page is not
    // chromeless, so a second header and a second container were both redundant.
    return <LoadingScreen message="Loading batch studies..." />
  }

  const studies = studiesData?.results || []
  const selectedStudy = studies.find((study) => study.id === selectedStudyId)

  /**
   * Relaunch an affected study with the configuration it always declared.
   *
   * Creates a NEW study and leaves the original untouched: overwriting would
   * destroy the evidence of what ran, which is exactly what someone who
   * published conclusions from it may need.
   *
   * The configuration arrives already normalised and validated — re-sending
   * what is stored is rejected in almost every shape. The page does show a
   * refusal now (#115, point 6), but the normalisation stays: it turns a 400
   * into a working relaunch instead of a message asking the reader to go and
   * fix a field that was never theirs.
   */
  const handleRelaunch = (sintering_config: SinteringConfig) => {
    if (!selectedStudy) return
    const payload = relaunchPayloadFor(selectedStudy, sintering_config)
    // Built and validated in one place: copying the study by hand dropped
    // the settings that decide what it measures, and resending an old grid
    // is rejected with a 400 this page cannot show.
    // relaunchRefusal clears a payload exactly when one exists, so this is the same
    // test it makes - and narrowing here is what lets mutate() see a non-null payload.
    if (!payload) {
      // Returning silently made this a dead button for the one case the page could
      // not normalise (#236). The message itself is a pure function, tested on its own.
      setCreateError(RELAUNCH_REFUSAL_MESSAGE)
      setCreateErrorAttempt((attempt) => attempt + 1)
      return
    }
    createStudy.mutate(payload)
  }

  return (
    <div className="mx-auto w-full max-w-6xl">
        {/* Breadcrumb */}
        <Link
          href={`/projects/${id}`}
          className="inline-flex items-center text-muted-foreground hover:text-foreground mb-6"
        >
          <ArrowLeft className="h-4 w-4 mr-2" />
          Back to {project?.name || 'Project'}
        </Link>

        <PageHeader
          eyebrow="PROJECT"
          title="Batch Simulations"
          description="Run parameter sweeps and compare results"
          actions={
            !showForm && (
              <Button
                onClick={() => {
                  setCreateError(null)
                  setShowForm(true)
                }}
              >
                <Plus className="h-4 w-4 mr-2" />
                New Batch Study
              </Button>
            )
          }
        />

        {createError && (
          <Alert key={createErrorAttempt} variant="destructive" className="mb-6">
            <AlertTriangle className="h-4 w-4" />
            <AlertDescription className="whitespace-pre-line">
              {createError}
            </AlertDescription>
          </Alert>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* Left: Form or Study List */}
          <div className="lg:col-span-1 space-y-4">
            {showForm ? (
              <div className="space-y-4">
                <Panel title="New batch study">
                  <BatchSimulationForm
                    onSubmit={(data) => {
                      setCreateError(null)
                      createStudy.mutate(data)
                    }}
                    isLoading={createStudy.isPending}
                  />
                </Panel>
                <Button
                  variant="outline"
                  className="w-full"
                  onClick={() => {
                    setCreateError(null)
                    setShowForm(false)
                  }}
                >
                  Cancel
                </Button>
              </div>
            ) : (
              <Card>
                <CardContent className="p-4">
                  <h3 className="font-medium mb-3">Previous Studies</h3>
                  {studies.length === 0 ? (
                    <p className="text-sm text-muted-foreground">
                      No batch studies yet. Create one to get started.
                    </p>
                  ) : (
                    <div className="space-y-2">
                      {studies.map((study) => (
                        <div
                          key={study.id}
                          className={`flex items-center gap-2 p-3 rounded-lg border transition-colors ${
                            selectedStudyId === study.id
                              ? 'bg-primary/10 border-primary'
                              : 'hover:bg-muted'
                          }`}
                        >
                          <button
                            onClick={() => setSelectedStudyId(study.id)}
                            className="flex-1 text-left"
                          >
                            <p className="font-medium truncate">{study.name}</p>
                            <p className="text-xs text-muted-foreground">
                              {study.completed_simulations}/{study.total_simulations} completed
                            </p>
                            {/* Cheap criterion: it may mark one study too
                                many, never one too few. Opening it applies
                                the exact test against its children. */}
                            {studyMayHaveRunWithoutSintering(study) && (
                              <p className="mt-1 inline-flex items-center gap-1 text-[11px] font-bold text-warning">
                                <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                                May have run without sintering
                              </p>
                            )}
                          </button>
                          {deleteConfirm === study.id ? (
                            <div className="flex gap-1">
                              <Button
                                variant="destructive"
                                size="sm"
                                onClick={() => deleteStudy.mutate(study.id)}
                                disabled={deleteStudy.isPending}
                              >
                                {deleteStudy.isPending ? '...' : 'Yes'}
                              </Button>
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => setDeleteConfirm(null)}
                              >
                                No
                              </Button>
                            </div>
                          ) : (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => setDeleteConfirm(study.id)}
                              className="text-muted-foreground hover:text-destructive"
                            >
                              <Trash2 className="h-4 w-4" />
                            </Button>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </CardContent>
              </Card>
            )}
          </div>

          {/* Right: Results */}
          <div className="lg:col-span-2 space-y-6">
            {selectedStudyId && studyResults ? (
              <>
                <SinteringWarning
                  study={{
                    created_at: selectedStudy?.created_at,
                    base_algorithm: studyResults.base_algorithm,
                    sintering_config: selectedStudy?.sintering_config,
                    total_simulations: selectedStudy?.total_simulations,
                  }}
                  childResults={studyResults.results}
                  isRelaunching={createStudy.isPending}
                  onRelaunch={handleRelaunch}
                />
                {/* Tab bar (P3): Results | Fractal Analysis — additive; the
                    Results tab content below is unchanged. */}
                <div className="flex gap-1 border-b">
                  <button
                    onClick={() => setActiveTab('results')}
                    className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
                      activeTab === 'results'
                        ? 'border-primary text-foreground'
                        : 'border-transparent text-muted-foreground hover:text-foreground'
                    }`}
                  >
                    Results
                  </button>
                  <button
                    onClick={() => setActiveTab('fractal')}
                    className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
                      activeTab === 'fractal'
                        ? 'border-primary text-foreground'
                        : 'border-transparent text-muted-foreground hover:text-foreground'
                    }`}
                  >
                    Fractal Analysis
                  </button>
                </div>
                {activeTab === 'fractal' ? (
                  <FractalAnalysisTab
                    projectId={id}
                    studyId={selectedStudyId}
                    results={studyResults}
                    onExportCsv={handleExport}
                    isExporting={isExporting}
                  />
                ) : (
                  <>
                    <BatchResultsTable
                      data={studyResults}
                      projectId={id}
                      onExport={handleExport}
                      onRefresh={() => refetchResults()}
                      onRunBoxCounting={handleRunBoxCounting}
                      isExporting={isExporting}
                      isRunningBoxCounting={isRunningBoxCounting}
                      /*
                        The handler exists only while THIS page's async run
                        polls (the captured context). On the sync path — or
                        after the poll ends — there is no live claim to
                        cancel, so no control renders (#379, JD-A-001).
                        And it renders only next to the study that actually
                        owns the run (release JD-A-002, ledger b12eaaf8):
                        passing it under any other selection would paint
                        a Cancel control inside a study with no claim,
                        attributed to the wrong study.
                      */
                      onCancelBoxCounting={
                        asyncBcRun && asyncBcRun.studyId === selectedStudyId
                          ? handleCancelBoxCounting
                          : undefined
                      }
                      isCancellingBoxCounting={isCancellingBoxCounting}
                    />
                  </>
                )}
                {/* Batch Projection Export — visible when ≥1 completed sim */}
                {studyResults.results.filter((r) => r.status === 'completed').length > 0 && (
                  <BatchProjectionExportPanel
                    projectId={id}
                    studyId={selectedStudyId}
                    simulations={studyResults.results
                      .filter((r) => r.status === 'completed')
                      .map((r) => ({
                        id: r.simulation_id,
                            // #191: one entry per varying parameter, and the
                        // value rendered as a value, not `[object Object]`.
                        name: simulationLabel(
                          r.parameters,
                          studyResults.parameter_grid,
                          studyResults.base_parameters,
                        ),
                        status: r.status,
                      }))}
                  />
                )}
                {/* #456 — direct simulation FRAKTAL analysis (one batch per sim) */}
                {studyResults.results.filter((r) => r.status === 'completed').length > 0 && (
                  <AnalyzeSimulationsPanel
                    projectId={id}
                    studyId={selectedStudyId}
                    simulations={studyResults.results
                      .filter((r) => r.status === 'completed')
                      .map((r) => ({
                        id: r.simulation_id,
                        name: simulationLabel(
                          r.parameters,
                          studyResults.parameter_grid,
                          studyResults.base_parameters,
                        ),
                      }))}
                  />
                )}
              </>
            ) : (
              <Card>
                <CardContent className="p-8 text-center">
                  <p className="text-muted-foreground">
                    {studies.length > 0
                      ? 'Select a study to view results'
                      : 'Create a batch study to run parameter sweeps'}
                  </p>
                </CardContent>
              </Card>
            )}
          </div>
        </div>
    </div>
  )
}
