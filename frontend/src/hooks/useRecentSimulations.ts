/**
 * The AI page's recent-simulations list, as a query with its own refresh
 * cadence (#405).
 *
 * The page used to load the list once into `useState` with no cadence and no
 * invalidation: after #398 disabled the global focus refetch, a simulation
 * finishing while the AI page was open kept a stale status until the manual
 * refresh button was clicked. Same contract as `useSimulations` (#398) and
 * `useFraktalAnalyses` (#399): a 2s cadence while any row is `queued` or
 * `running`, stopping the moment nothing is pending, and never polling in
 * the background.
 */
'use client'

import { useQuery } from '@tanstack/react-query'
import { aiApi, type RecentSimulation } from '@/lib/ai-api'

export function useRecentSimulations(enabled: boolean) {
  return useQuery({
    queryKey: ['ai-recent-simulations'],
    queryFn: () => aiApi.getRecentSimulations(),
    enabled,
    // The list owns its refresh cadence while work is pending (#405): the
    // query client disables refetchOnWindowFocus, so a run that finishes
    // while the user is in another tab must still flip its row within one
    // cadence tick. Same 2s interval the sibling lists use; it stops the
    // moment no row is queued or running.
    refetchInterval: (query) => {
      const rows = query.state.data?.simulations
      if (rows?.some((s) => s.status === 'queued' || s.status === 'running')) {
        return 2000
      }
      return false
    },
  })
}

export type { RecentSimulation }
