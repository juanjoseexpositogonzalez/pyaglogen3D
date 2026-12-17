'use client'

/**
 * #456 — study picker + AnalyzeSimulationsPanel for the FRAKTAL batch page.
 *
 * The batch page has no study context, so this wrapper lists the project's
 * studies, lets the user pick one and loads its completed simulations before
 * rendering the shared panel.
 */
import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { Select } from '@/components/ui/select'
import { Label } from '@/components/ui/label'
import { Callout } from '@/components/kit/Callout'
import { studiesApi } from '@/lib/api'
import { simulationLabel } from '@/lib/projectionLabel'

import { AnalyzeSimulationsPanel } from './AnalyzeSimulationsPanel'

export interface AnalyzeSimulationsStudySectionProps {
  projectId: string
}

export function AnalyzeSimulationsStudySection({
  projectId,
}: AnalyzeSimulationsStudySectionProps) {
  const [studyId, setStudyId] = useState<string>('')

  const studiesQuery = useQuery({
    queryKey: ['studies', projectId],
    queryFn: () => studiesApi.list(projectId),
  })

  const studies = studiesQuery.data?.results ?? []

  const resultsQuery = useQuery({
    queryKey: ['study-results', projectId, studyId],
    queryFn: () => studiesApi.getResults(projectId, studyId),
    enabled: studyId.length > 0,
  })

  const simulations = useMemo(() => {
    const data = resultsQuery.data
    if (!data) return []
    return data.results
      .filter((r) => r.status === 'completed')
      .map((r) => ({
        id: r.simulation_id,
        name: simulationLabel(
          r.parameters,
          data.parameter_grid,
          data.base_parameters,
        ),
      }))
  }, [resultsQuery.data])

  return (
    <div className="mt-6 space-y-3">
      <div className="space-y-1">
        <Label htmlFor="analyze-study-select" className="text-xs">
          Study
        </Label>
        <Select
          id="analyze-study-select"
          aria-label="Study"
          value={studyId}
          onChange={(e) => setStudyId(e.target.value)}
          options={[
            { value: '', label: 'Select a study...' },
            ...studies.map((s) => ({ value: s.id, label: s.name })),
          ]}
        />
      </div>

      {studiesQuery.isError && (
        <Callout tone="danger" title="Could not load studies." />
      )}

      {!studiesQuery.isLoading && !studiesQuery.isError && studies.length === 0 && (
        <Callout tone="info" title="This project has no studies yet." />
      )}

      {resultsQuery.isError && (
        <Callout tone="danger" title="Could not load the study's simulations." />
      )}

      {studyId && resultsQuery.isFetching && (
        <p className="text-xs text-ink-muted">Loading simulations...</p>
      )}

      {studyId && resultsQuery.data && simulations.length === 0 && (
        <Callout
          tone="info"
          title="This study has no completed simulations yet."
        />
      )}

      {studyId && simulations.length > 0 && (
        <AnalyzeSimulationsPanel
          projectId={projectId}
          studyId={studyId}
          simulations={simulations}
        />
      )}
    </div>
  )
}
