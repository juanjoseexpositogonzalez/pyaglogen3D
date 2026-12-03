/**
 * #190 — the simulations list paginates: «Cargar más» reveals page 2, and the
 * page says how many of N it is showing.
 *
 * The list asked for `/simulations/` with no pagination parameters and the
 * backend answered PAGE_SIZE=20 rows while the screen behaved as if that
 * were everything. The contract (option A, decided with the person): a real
 * «Load more» on the list — the user reaches ALL their runs from there —
 * plus the honest count («Showing X of N»).
 *
 * These witnesses pin the hook contract:
 * - the first page renders 20 rows and the full count is 25: there IS more;
 * - fetching the next page concatenates the rows (25 visible after the
 *   click, no duplicates);
 * - the 2s cadence while any row is queued/running is preserved across ALL
 *   loaded pages (#398's contract — a pending run on page 2 must keep the
 *   whole list refreshing);
 * - the cadence stops when nothing is pending.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement, type ReactNode } from 'react'

import { useSimulations } from '@/hooks/useSimulations'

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

const sim = (i: number, status = 'completed') => ({
  id: `sim-${i}`,
  name: `Simulation ${i}`,
  algorithm: 'tunable_cc',
  status,
  parameters: { n_particles: 100 },
  seed: i,
  metrics: null,
  execution_time_ms: null,
  created_at: '2026-12-01T10:00:00Z',
  completed_at: null,
})

/*
  The REAL backend shape (JD-A-001/JD-B-001 of the round-1 review): DRF
  PageNumberPagination — the cursor is ?page=N, never ?offset. Round 1 of
  this PR fabricated offset URLs and the suite certified a cursor the
  backend never emits, green while the feature was broken against the
  real API.
*/
function pageBody(page: number, count: number) {
  const offset = (page - 1) * 20
  const rows = Array.from({ length: Math.min(20, count - offset) }, (_, i) =>
    sim(offset + i),
  )
  const next =
    offset + rows.length < count
      ? `http://localhost/api/v1/projects/p1/simulations/?page=${page + 1}`
      : null
  return { count, next, previous: page > 1 ? 'prev' : null, results: rows }
}

function makeWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client: queryClient }, children)
  }
  return Wrapper
}

// ---------- test suite ----------

describe('useSimulations pagination (#190)', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.useFakeTimers()
    global.fetch = vi.fn()
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('returns the first page with the full count reachable', async () => {
    const fetchMock = global.fetch as ReturnType<typeof vi.fn>
    fetchMock.mockImplementation(async (url: unknown) => {
      const u = String(url)
      if (u.includes('page=2')) return jsonResponse(200, pageBody(2, 25))
      return jsonResponse(200, pageBody(1, 25))
    })

    const { result } = renderHook(() => useSimulations('p1'), {
      wrapper: makeWrapper(),
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })

    // The hook exposes the flat rows AND the pagination facts.
    expect(result.current.data?.pages.length).toBe(1)
    expect(result.current.data?.pages[0].results.length).toBe(20)
    expect(result.current.data?.pages[0].count).toBe(25)
    expect(result.current.hasNextPage).toBe(true)
  })

  it('fetchNextPage concatenates page 2: all 25 visible, no duplicates', async () => {
    const fetchMock = global.fetch as ReturnType<typeof vi.fn>
    fetchMock.mockImplementation(async (url: unknown) => {
      const u = String(url)
      if (u.includes('page=2')) return jsonResponse(200, pageBody(2, 25))
      return jsonResponse(200, pageBody(1, 25))
    })

    // Assert against the QUERY CACHE, not the hook's rendered snapshot:
    // the cache updates the moment the fetch resolves, immune to the
    // observer-notification macrotask that fake timers make flaky.
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    function Wrapper({ children }: { children: ReactNode }) {
      return createElement(QueryClientProvider, { client: queryClient }, children)
    }
    const { result } = renderHook(() => useSimulations('p1'), { wrapper: Wrapper })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })

    await act(async () => {
      await result.current.fetchNextPage()
    })

    const cached = queryClient.getQueryData<{
      pages: Array<{ results: Array<{ id: string }>; count: number }>
      pageParams: unknown[]
    }>(['simulations', 'p1', undefined])
    expect(cached?.pages.length).toBe(2)
    const allRows = cached?.pages.flatMap((p) => p.results) ?? []
    expect(allRows.length).toBe(25)
    const ids = new Set(allRows.map((r) => r.id))
    expect(ids.size).toBe(25)
    expect(cached?.pageParams.length).toBe(2)
    // The second page's cursor was the first page's `next` URL, verbatim.
    expect(cached?.pageParams[1]).toBe(
      'http://localhost/api/v1/projects/p1/simulations/?page=2',
    )
  })

  it('keeps the 2s cadence while ANY loaded row is queued or running (#398 preserved)', async () => {
    const fetchMock = global.fetch as ReturnType<typeof vi.fn>
    fetchMock.mockImplementation(async (url: unknown) => {
      const u = String(url)
      if (u.includes('page=2')) {
        return jsonResponse(200, {
          ...pageBody(2, 25),
          results: [sim(20, 'running'), ...Array.from({ length: 4 }, (_, i) => sim(21 + i))],
        })
      }
      return jsonResponse(200, pageBody(1, 25))
    })

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    function Wrapper({ children }: { children: ReactNode }) {
      return createElement(QueryClientProvider, { client: queryClient }, children)
    }
    const { result } = renderHook(() => useSimulations('p1'), { wrapper: Wrapper })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    await act(async () => {
      await result.current.fetchNextPage()
    })
    expect(global.fetch).toHaveBeenCalledTimes(2)

    // A running row on page 2 keeps the cadence alive, and an infinite
    // query's refetch refreshes EVERY loaded page — so one cadence tick
    // fires one fetch per page (2 pages → 2 fetches). That is the correct
    // #398 contract at the pagination era: the whole visible list stays
    // fresh, page 2 included.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(4)
    // Both pages were re-asked, page 1 first (order is page order).
    const tickUrls = fetchMock.mock.calls
      .slice(2)
      .map((c: unknown[]) => String(c[0]))
    expect(tickUrls.some((u: string) => u.includes('page=2'))).toBe(true)
    expect(tickUrls.some((u: string) => !u.includes('page='))).toBe(true)
  })

  it('stops the cadence when every loaded row is terminal', async () => {
    const fetchMock = global.fetch as ReturnType<typeof vi.fn>
    fetchMock.mockImplementation(() =>
      Promise.resolve(jsonResponse(200, pageBody(1, 3))),
    )

    renderHook(() => useSimulations('p1'), { wrapper: makeWrapper() })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(1)
  })
})
