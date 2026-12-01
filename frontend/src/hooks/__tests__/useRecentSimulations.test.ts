/**
 * Tests for the recent-simulations list cadence (#405).
 *
 * Covers:
 *   - The list refetches on the 2s cadence while any row is queued or
 *     running, mirroring useSimulations (#398) and useFraktalAnalyses
 *     (#399); the global focus refetch is off, so the cadence is the only
 *     thing that flips a row that finished while the user was elsewhere.
 *   - A row that completes actually flips in the rendered data (the
 *     issue's outcome, not just fetch counts).
 *   - The cadence stops when no row is queued or running, and the query
 *     never polls in the background (no refetchIntervalInBackground).
 *   - The hook stays disabled without access (the page loads it only when
 *     the access check passed).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement, type ReactNode } from 'react'

import { useRecentSimulations } from '@/hooks/useRecentSimulations'

// ---------- helpers ----------

function jsonResponse(status: number, body: unknown): Response {
  return {
    status,
    ok: status >= 200 && status < 300,
    headers: {
      get: (name: string) =>
        name.toLowerCase() === 'content-type' ? 'application/json' : null,
    },
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response
}

function recentPayload(status: string) {
  return {
    simulations: [
      {
        id: 'sim-1',
        name: 'A simulation',
        algorithm: 'tunable_cc',
        status,
        n_particles: 100,
        project_id: 'p-1',
        project_name: 'Project',
        created_at: '2026-12-01T10:00:00Z',
        completed_at: null,
        metrics: {
          fractal_dimension: null,
          radius_of_gyration: 0,
        },
      },
    ],
  }
}

function makeWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  // Named, not anonymous: an unnamed component has no display name to show
  // in a React tree, and the lint rule that says so is right.
  function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client: queryClient }, children)
  }
  return Wrapper
}

// ---------- test suite ----------

describe('useRecentSimulations cadence (#405)', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.useFakeTimers()
    global.fetch = vi.fn()
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('refetches on the 2s cadence while a row is queued', async () => {
    ;(global.fetch as ReturnType<typeof vi.fn>).mockImplementation(() =>
      Promise.resolve(jsonResponse(200, recentPayload('queued')))
    )

    const { result } = renderHook(() => useRecentSimulations(true), {
      wrapper: makeWrapper(),
    })

    // First fetch resolves the queued row.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(result.current.data?.simulations[0].status).toBe('queued')
    expect(global.fetch).toHaveBeenCalledTimes(1)

    // One cadence tick later the list refetches on its own.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(2)

    // And keeps refetching while work is still pending.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(3)
  })

  it('refetches on the 2s cadence while a row is running', async () => {
    // The other literal of the predicate: a regression dropping 'running'
    // from it must fail here, not silently pass.
    ;(global.fetch as ReturnType<typeof vi.fn>).mockImplementation(() =>
      Promise.resolve(jsonResponse(200, recentPayload('running')))
    )

    const { result } = renderHook(() => useRecentSimulations(true), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(result.current.data?.simulations[0].status).toBe('running')

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(2)
  })

  it('flips a row that completes: the rendered data updates within one cadence tick', async () => {
    // The issue's actual outcome: a simulation finishing while the user is
    // elsewhere must not keep rendering queued. First fetch answers queued,
    // the cadence refetch answers completed, and the row flips in data.
    ;(global.fetch as ReturnType<typeof vi.fn>)
      .mockImplementationOnce(() =>
        Promise.resolve(jsonResponse(200, recentPayload('queued')))
      )
      .mockImplementationOnce(() =>
        Promise.resolve(jsonResponse(200, recentPayload('completed')))
      )

    const { result } = renderHook(() => useRecentSimulations(true), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(result.current.data?.simulations[0].status).toBe('queued')

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    // react-query's notifyManager batches observer notifications on its own
    // macrotask: the query state already says completed, the hook's rendered
    // data catches up a tick later. Flush that tick before asserting (the
    // #399 suite measured the same ~100ms).
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100)
    })
    expect(result.current.data?.simulations[0].status).toBe('completed')
    expect(result.current.dataUpdatedAt).toBeGreaterThan(0)

    // With the row terminal the cadence stops: no further fetch.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(2)
  })

  it('never polls in the background: no refetchIntervalInBackground on the query', async () => {
    // The decision documented in #398/#399: a hidden tab polls nothing. If
    // someone adds refetchIntervalInBackground: true to this hook, this
    // fails — asserted on the query options, not by simulating jsdom
    // visibility (which is not settable there).
    ;(global.fetch as ReturnType<typeof vi.fn>).mockImplementation(() =>
      Promise.resolve(jsonResponse(200, recentPayload('queued')))
    )

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    function Wrapper({ children }: { children: ReactNode }) {
      return createElement(QueryClientProvider, { client: queryClient }, children)
    }
    renderHook(() => useRecentSimulations(true), { wrapper: Wrapper })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })

    const query = queryClient.getQueryCache().find({
      queryKey: ['ai-recent-simulations'],
    })
    expect(query).toBeDefined()
    const options = query?.options as { refetchIntervalInBackground?: boolean }
    expect(options.refetchIntervalInBackground).toBeFalsy()
  })

  it('stays disabled without access: no fetch until the page enables it', async () => {
    ;(global.fetch as ReturnType<typeof vi.fn>).mockImplementation(() =>
      Promise.resolve(jsonResponse(200, recentPayload('completed')))
    )

    renderHook(() => useRecentSimulations(false), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(global.fetch).not.toHaveBeenCalled()
  })
})
