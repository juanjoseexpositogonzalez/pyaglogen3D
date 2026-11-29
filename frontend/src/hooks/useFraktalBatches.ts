'use client'

import { useQuery } from '@tanstack/react-query'
import { fraktalApi } from '@/lib/api'

export function useFraktalBatches(projectId: string) {
  return useQuery({
    queryKey: ['fraktal-batches', projectId],
    queryFn: () => fraktalApi.listBatches(projectId),
    enabled: !!projectId,
    // Same cadence contract as the analyses list (#399): batch rows carry a
    // live AnalysisStatus and the project page renders StatusChips from this
    // query, so a batch that finishes while the user is elsewhere flips its
    // row within one cadence tick of the tab becoming visible again.
    refetchInterval: (query) => {
      const rows = query.state.data?.results
      if (rows?.some((b) => b.status === 'queued' || b.status === 'running')) {
        return 2000
      }
      return false
    },
  })
}
