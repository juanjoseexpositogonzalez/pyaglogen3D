/**
 * Tests for the useFraktalAnalyses list cadence (#399).
 *
 * Covers:
 *   - The list refetches on the 2s cadence while any row is queued or
 *     running (both literals of the predicate), mirroring useSimulations
 *     from #398; the global focus refetch is off, so the cadence is the
 *     only thing that flips a row that finished while the user was
 *     elsewhere.
 *   - A row that completes actually flips in the rendered data (the
 *     issue's outcome, not just fetch counts).
 *   - The cadence stops when no row is queued or running, and the query
 *     never polls in the background (no refetchIntervalInBackground).
 *   - Previous behavior still holds: the hook fetches the analyses list
 *     and stays disabled without a project id.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderHook, act, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement, type ReactNode } from 'react'

import { useFraktalAnalyses } from '@/hooks/useFraktalAnalyses'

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

const PROJECT_ID = 'proj-123'

function analysesPayload(status: string) {
  return {
    count: 1,
    next: null,
    previous: null,
    results: [
      {
        id: 'analysis-1',
        model: 'granulated_2012',
        source_type: 'uploaded_image',
        status,
        created_at: '2026-11-29T10:00:00Z',
      },
    ],
  }
}

function makeWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  // Named, not anonymous: an unnamed component has no display name to show in a
  // React tree, and the lint rule that says so is right.
  function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client: queryClient }, children)
  }
  return Wrapper
}

// ---------- test suite ----------

describe('useFraktalAnalyses cadence (#399)', () => {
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
      Promise.resolve(jsonResponse(200, analysesPayload('queued')))
    )

    const { result } = renderHook(() => useFraktalAnalyses(PROJECT_ID), {
      wrapper: makeWrapper(),
    })

    // First fetch resolves the queued row.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(result.current.data?.results[0].status).toBe('queued')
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
      Promise.resolve(jsonResponse(200, analysesPayload('running')))
    )

    const { result } = renderHook(() => useFraktalAnalyses(PROJECT_ID), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(result.current.data?.results[0].status).toBe('running')

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(2)
  })

  it('flips a row that completes: the rendered data updates within one cadence tick', async () => {
    // The issue's actual outcome: an analysis finishing while the user is
    // elsewhere must not keep rendering queued. First fetch answers queued,
    // the cadence refetch answers completed, and the row flips in data.
    ;(global.fetch as ReturnType<typeof vi.fn>)
      .mockImplementationOnce(() =>
        Promise.resolve(jsonResponse(200, analysesPayload('queued')))
      )
      .mockImplementationOnce(() =>
        Promise.resolve(jsonResponse(200, analysesPayload('completed')))
      )

    const { result } = renderHook(() => useFraktalAnalyses(PROJECT_ID), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(result.current.data?.results[0].status).toBe('queued')

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    // react-query's notifyManager batches observer notifications on its own
    // macrotask: the query state already says completed, the hook's rendered
    // data catches up a tick later. Flush that tick before asserting.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100)
    })
    expect(result.current.data?.results[0].status).toBe('completed')
    expect(result.current.dataUpdatedAt).toBeGreaterThan(0)

    // With the row terminal the cadence stops: no further fetch.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(2)
  })

  it('never polls in the background: no refetchIntervalInBackground on the query', async () => {
    // The decision documented in the PR: a hidden tab polls nothing. If
    // someone adds refetchIntervalInBackground: true, this fails.
    ;(global.fetch as ReturnType<typeof vi.fn>).mockImplementation(() =>
      Promise.resolve(jsonResponse(200, analysesPayload('queued')))
    )

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    function Wrapper({ children }: { children: ReactNode }) {
      return createElement(QueryClientProvider, { client: queryClient }, children)
    }
    renderHook(() => useFraktalAnalyses(PROJECT_ID), {
      wrapper: Wrapper,
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })

    const query = queryClient.getQueryCache().find({
      queryKey: ['fraktal', PROJECT_ID],
    })
    expect(query).toBeDefined()
    const options = query?.options as { refetchIntervalInBackground?: boolean }
    expect(options.refetchIntervalInBackground).toBeFalsy()
  })

  it('stops the cadence when every row is in a terminal state', async () => {
    ;(global.fetch as ReturnType<typeof vi.fn>).mockImplementation(() =>
      Promise.resolve(jsonResponse(200, analysesPayload('completed')))
    )

    const { result } = renderHook(() => useFraktalAnalyses(PROJECT_ID), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(result.current.data?.results[0].status).toBe('completed')
    expect(global.fetch).toHaveBeenCalledTimes(1)

    // Three cadence ticks with nothing pending: no refetch happens.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(1)
  })
})

describe('useFraktalAnalyses previous behavior', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    global.fetch = vi.fn()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('fetches the project-scoped analyses list', async () => {
    ;(global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue(
      jsonResponse(200, analysesPayload('completed'))
    )

    const { result } = renderHook(() => useFraktalAnalyses(PROJECT_ID), {
      wrapper: makeWrapper(),
    })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(result.current.data?.results).toHaveLength(1)

    const calledUrl = (global.fetch as ReturnType<typeof vi.fn>).mock
      .calls[0][0]
    expect(calledUrl).toContain(`/projects/${PROJECT_ID}/fraktal/`)
  })

  it('is disabled when projectId is empty', () => {
    const { result } = renderHook(() => useFraktalAnalyses(''), {
      wrapper: makeWrapper(),
    })

    // Should NOT fire a fetch — query is disabled
    expect(result.current.fetchStatus).toBe('idle')
    expect(global.fetch).not.toHaveBeenCalled()
  })
})
