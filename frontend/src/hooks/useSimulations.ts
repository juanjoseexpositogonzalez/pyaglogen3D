'use client'

import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { simulationsApi } from '@/lib/api'
import type { CreateSimulationInput } from '@/lib/types'

export function useSimulations(projectId: string, params?: Record<string, string>) {
  return useInfiniteQuery({
    queryKey: ['simulations', projectId, params],
    queryFn: ({ pageParam }) => {
      // The cursor is the backend's own `next` URL, passed through whole —
      // page 1 is null (no offset: the backend's PAGE_SIZE answers 20),
      // and every later page is the exact URL the previous page's `next`
      // carried. Never a bare numeric offset as the param: react-query's
      // fetchNextPage mishandles a falsy `0` pageParam (measured: pages
      // never concatenate), and the URL is authoritative anyway (#190).
      if (pageParam === null) {
        return simulationsApi.list(projectId, params)
      }
      const offset =
        new URL(pageParam, 'http://localhost').searchParams.get('offset')
      return simulationsApi.list(projectId, {
        ...(params ?? {}),
        ...(offset ? { offset } : {}),
      })
    },
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => {
      // The backend's `next` URL is the next cursor, verbatim; a null
      // `next` means the pages loaded so far are everything (#190).
      return lastPage.next ?? null
    },
    enabled: !!projectId,
    // The list owns its refresh cadence while work is pending (#397/#398):
    // the query client disables refetchOnWindowFocus, so a run that
    // finishes while the user is in another tab must still flip its row
    // within one cadence tick. The predicate reads EVERY loaded page — a
    // pending row on page 2 keeps the whole list refreshing — and stops
    // the moment no row is queued or running.
    refetchInterval: (query) => {
      const pages = query.state.data?.pages
      const rows = pages?.flatMap((page) => page.results)
      if (rows?.some((s) => s.status === 'queued' || s.status === 'running')) {
        return 2000
      }
      return false
    },
  })
}

export function useSimulation(projectId: string, id: string) {
  return useQuery({
    queryKey: ['simulations', projectId, id],
    queryFn: () => simulationsApi.get(projectId, id),
    enabled: !!projectId && !!id,
    // Poll while simulation is running
    refetchInterval: (query) => {
      const status = query.state.data?.status
      if (status === 'queued' || status === 'running') {
        return 2000 // Poll every 2 seconds
      }
      return false
    },
  })
}

export function useCreateSimulation(projectId: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (data: CreateSimulationInput) =>
      simulationsApi.create(projectId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['simulations', projectId] })
      queryClient.invalidateQueries({ queryKey: ['projects', projectId] })
    },
  })
}

export function useDeleteSimulation(projectId: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (id: string) => simulationsApi.delete(projectId, id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['simulations', projectId] })
      queryClient.invalidateQueries({ queryKey: ['projects', projectId] })
    },
  })
}

export function useSimulationGeometry(simulationId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['geometry', simulationId],
    queryFn: () => simulationsApi.getGeometry(simulationId),
    enabled: enabled && !!simulationId,
    staleTime: Infinity, // Geometry data doesn't change
  })
}

export function useNeighborGraph(projectId: string, simulationId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['neighbor-graph', projectId, simulationId],
    queryFn: () => simulationsApi.getNeighborGraph(projectId, simulationId),
    enabled: enabled && !!projectId && !!simulationId,
    staleTime: Infinity, // Graph data doesn't change for a completed simulation
  })
}
