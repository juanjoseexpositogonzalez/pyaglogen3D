/**
 * #511: "Run fractal estimators" — the study's 3D estimators after the fact,
 * with the estimator selection and `force`, and their distributions in the
 * Fractal Analysis tab.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import React from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('next/dynamic', () => ({
  default: () =>
    function DynamicStub() {
      return null
    },
}))
vi.mock('react-plotly.js', () => ({ default: () => <div data-testid="plotly" /> }))

import { RunFractalEstimatorsPanel } from '../RunFractalEstimatorsPanel'
import { FractalAnalysisTab } from '../FractalAnalysisTab'
import type {
  ParametricStudyResults,
  StudyEstimatorStats,
  StudyFractalAnalysisSummary,
} from '@/lib/types'

const fetchMock = vi.fn()

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

type Call = { url: string; method?: string; body?: string }

let queryClient: QueryClient
let calls: Call[]

beforeEach(() => {
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  calls = []
  fetchMock.mockReset()
  globalThis.fetch = fetchMock as unknown as typeof fetch
})

afterEach(() => {
  vi.useRealTimers()
})

function record(url: string | URL, init?: RequestInit): void {
  calls.push({
    url: String(url),
    method: init?.method,
    body: typeof init?.body === 'string' ? init.body : undefined,
  })
}

function renderPanel() {
  return render(
    <QueryClientProvider client={queryClient}>
      <RunFractalEstimatorsPanel projectId="proj-1" studyId="study-1" pollIntervalMs={1} />
    </QueryClientProvider>,
  )
}

describe('RunFractalEstimatorsPanel', () => {
  it('cannot run until an estimator is picked', () => {
    renderPanel()

    expect((screen.getByTestId('run-fe') as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByLabelText('Sandbox'))
    expect((screen.getByTestId('run-fe') as HTMLButtonElement).disabled).toBe(false)
  })

  it('posts the picked estimators in backend order and the force flag', async () => {
    fetchMock.mockImplementation((url: string | URL, init?: RequestInit) => {
      record(url, init)
      if (init?.method !== 'POST') {
        return Promise.resolve(jsonResponse(404, { detail: 'Not found.' }))
      }
      return Promise.resolve(
        jsonResponse(200, {
          status: 'completed',
          message: 'Fractal estimators completed: 2 processed, 1 skipped (already done), 0 failed',
          results: { total: 3, processed: 2, skipped: 1, failed: 0, errors: [] },
        }),
      )
    })
    renderPanel()

    fireEvent.click(screen.getByLabelText('Lacunarity'))
    fireEvent.click(screen.getByLabelText('PH₀'))
    fireEvent.click(screen.getByLabelText('Recompute stored estimators (force)'))
    fireEvent.click(screen.getByTestId('run-fe'))

    expect(
      await screen.findByText('2 processed, 1 skipped (already done), 0 failed'),
    ).toBeTruthy()
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.url).toContain('/projects/proj-1/studies/study-1/run-fractal-estimators/')
    expect(JSON.parse(post.body!)).toEqual({ estimators: ['ph0', 'lacunarity'], force: true })
  })

  it('polls an asynchronous run to the end and shows its progress', async () => {
    let polls = 0
    fetchMock.mockImplementation((url: string | URL, init?: RequestInit) => {
      record(url, init)
      if (init?.method === 'POST') {
        return Promise.resolve(jsonResponse(202, { task_id: 'fe-1', total: 40 }))
      }
      if (!String(url).includes('task_id=')) {
        return Promise.resolve(jsonResponse(404, { detail: 'Not found.' }))
      }
      polls += 1
      return Promise.resolve(
        jsonResponse(
          200,
          polls < 2
            ? { task_id: 'fe-1', status: 'processing', progress: 0.25, current: 10, total: 40 }
            : {
                task_id: 'fe-1',
                status: 'done',
                progress: 1,
                current: 40,
                total: 40,
                processed: 39,
                skipped: 0,
                failed: 1,
              },
        ),
      )
    })
    renderPanel()

    fireEvent.click(screen.getByLabelText('Sandbox'))
    fireEvent.click(screen.getByTestId('run-fe'))

    expect(await screen.findByText('39 processed, 0 skipped (already done), 1 failed')).toBeTruthy()
    expect(calls.some((c) => c.url.includes('/run-fractal-estimators/status/?task_id=fe-1'))).toBe(
      true,
    )
  })

  it('cancels a run in flight', async () => {
    let release: (() => void) | undefined
    fetchMock.mockImplementation((url: string | URL, init?: RequestInit) => {
      record(url, init)
      if (String(url).includes('/cancel/')) {
        release?.()
        return Promise.resolve(jsonResponse(200, { status: 'cancelled', task_id: 'fe-1' }))
      }
      if (init?.method === 'POST') {
        return Promise.resolve(jsonResponse(202, { task_id: 'fe-1', total: 40 }))
      }
      if (!String(url).includes('task_id=')) {
        return Promise.resolve(jsonResponse(404, { detail: 'Not found.' }))
      }
      return new Promise<Response>((resolve) => {
        release = () =>
          resolve(
            jsonResponse(200, {
              task_id: 'fe-1',
              status: 'cancelled',
              progress: 0,
              current: 0,
              total: 40,
            }),
          )
      })
    })
    renderPanel()

    fireEvent.click(screen.getByLabelText('Sandbox'))
    fireEvent.click(screen.getByTestId('run-fe'))
    fireEvent.click(await screen.findByTestId('cancel-fe'))

    expect(await screen.findByText('Run cancelled')).toBeTruthy()
    expect(calls.some((c) => c.method === 'POST' && c.url.includes('/run-fractal-estimators/cancel/'))).toBe(true)
  })

  it('picks up a run already in flight when it mounts, with Cancel', async () => {
    let polls = 0
    fetchMock.mockImplementation((url: string | URL, init?: RequestInit) => {
      record(url, init)
      if (!String(url).includes('task_id=')) {
        return Promise.resolve(
          jsonResponse(200, { task_id: 'fe-9', status: 'processing', progress: 0.5, current: 20, total: 40 }),
        )
      }
      polls += 1
      return Promise.resolve(
        jsonResponse(
          200,
          polls < 3
            ? { task_id: 'fe-9', status: 'processing', progress: 0.5, current: 20, total: 40 }
            : { task_id: 'fe-9', status: 'done', progress: 1, current: 40, total: 40, processed: 40, skipped: 0, failed: 0 },
        ),
      )
    })
    renderPanel()

    expect(await screen.findByTestId('cancel-fe')).toBeTruthy()
    expect(await screen.findByText('40 processed, 0 skipped (already done), 0 failed')).toBeTruthy()
    // Nothing was posted: the panel followed the existing run.
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('stops polling when it unmounts', async () => {
    fetchMock.mockImplementation((url: string | URL, init?: RequestInit) => {
      record(url, init)
      return Promise.resolve(
        jsonResponse(200, { task_id: 'fe-9', status: 'processing', progress: 0, current: 0, total: 40 }),
      )
    })
    const view = renderPanel()
    await screen.findByTestId('cancel-fe')
    view.unmount()
    const after = calls.length
    await new Promise((resolve) => setTimeout(resolve, 30))

    expect(calls.length - after).toBeLessThanOrEqual(1)
  })

  it('shows the error of a failed request', async () => {
    fetchMock.mockImplementation((url: string | URL, init?: RequestInit) => {
      record(url, init)
      return Promise.resolve(
        init?.method === 'POST'
          ? jsonResponse(409, { detail: 'A fractal-estimators run is already in flight for this study' })
          : jsonResponse(404, { detail: 'Not found.' }),
      )
    })
    renderPanel()

    fireEvent.click(screen.getByLabelText('Sandbox'))
    fireEvent.click(screen.getByTestId('run-fe'))

    expect((await screen.findByTestId('run-fe-error')).textContent).toContain('already in flight')
  })
})

// ---------------------------------------------------------------------------
// Distributions in the tab
// ---------------------------------------------------------------------------

function stats(values: number[]): StudyEstimatorStats {
  return {
    n: values.length,
    mean: null,
    median: null,
    q1: null,
    q3: null,
    min: null,
    max: null,
    values,
    insufficient_levels: 0,
    errors: 0,
  }
}

function results(): ParametricStudyResults {
  return {
    study_id: 'study-1',
    name: 'Study A',
    description: '',
    base_algorithm: 'tunable',
    base_parameters: {},
    parameter_grid: { Df: [2.3] },
    status: 'completed',
    progress: { total: 0, completed: 0, failed: 0, running: 0 },
    results: [],
  } as ParametricStudyResults
}

function renderTab(summary: StudyFractalAnalysisSummary) {
  fetchMock.mockImplementation((url: string | URL) =>
    Promise.resolve(
      String(url).includes('/run-fractal-estimators/status/')
        ? jsonResponse(404, { detail: 'Not found.' })
        : jsonResponse(200, summary),
    ),
  )
  return render(
    <QueryClientProvider client={queryClient}>
      <FractalAnalysisTab
        projectId="proj-1"
        studyId="study-1"
        results={results()}
        onExportCsv={vi.fn()}
      />
    </QueryClientProvider>,
  )
}

describe('FractalAnalysisTab — stored fractal estimators', () => {
  it('shows a panel for every stored estimator the summary carries', async () => {
    renderTab({
      study_id: 'study-1',
      configs: [
        {
          config: { Df: 2.3 },
          estimators: {
            rg: stats([]),
            bc_legacy: stats([]),
            bc_windowed: stats([]),
            ph0: stats([1.7]),
            ahlfors_regularity_ratio: stats([1.4]),
          },
        },
      ],
    })

    // One value → the panel's "not enough data" state, with its label.
    expect((await screen.findByTestId('fa-dist-0-ph0-not-enough')).textContent).toContain('PH₀ Df')
    expect(screen.getByTestId('fa-dist-0-ahlfors_regularity_ratio-not-enough').textContent).toContain(
      'Ahlfors ratio',
    )
    expect(screen.queryByText('Sandbox Df')).toBeNull()
  })

  it('shows the FRAKTAL medians when the summary carries them (#512)', async () => {
    renderTab({
      study_id: 'study-1',
      configs: [
        {
          config: { Df: 2.3 },
          estimators: {
            rg: stats([]),
            bc_legacy: stats([]),
            bc_windowed: stats([]),
            fraktal_df: stats([1.8]),
            fraktal_kf: stats([1.3]),
          },
        },
      ],
    })

    expect((await screen.findByTestId('fa-dist-0-fraktal_df-not-enough')).textContent).toContain(
      'FRAKTAL Df (median)',
    )
    expect(screen.getByTestId('fa-dist-0-fraktal_kf-not-enough').textContent).toContain(
      'FRAKTAL kf (median)',
    )
  })

  it('keeps today\u2019s panels for a study without estimators', async () => {
    renderTab({
      study_id: 'study-1',
      configs: [
        {
          config: { Df: 2.3 },
          estimators: { rg: stats([]), bc_legacy: stats([]), bc_windowed: stats([]) },
        },
      ],
    })

    await screen.findByTestId('fa-dist-0-rg-no-data')
    expect(screen.queryByText('PH₀ Df')).toBeNull()
    expect(screen.getByTestId('run-fe')).toBeTruthy()
  })

  it('refreshes the distributions once a run ends', async () => {
    renderTab({ study_id: 'study-1', configs: [] })
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    const before = fetchMock.mock.calls.length
    fetchMock.mockImplementation((url: string | URL, init?: RequestInit) =>
      Promise.resolve(
        String(url).includes('/run-fractal-estimators/status/')
          ? jsonResponse(404, { detail: 'Not found.' })
          : init?.method === 'POST'
          ? jsonResponse(200, {
              status: 'completed',
              message: 'ok',
              results: { total: 0, processed: 0, skipped: 0, failed: 0, errors: [] },
            })
          : jsonResponse(200, { study_id: 'study-1', configs: [] }),
      ),
    )

    fireEvent.click(screen.getByLabelText('Sandbox'))
    fireEvent.click(screen.getByTestId('run-fe'))

    await waitFor(() => {
      const refetched = fetchMock.mock.calls
        .slice(before)
        .some(([url]) => String(url).includes('/fractal-analysis/'))
      expect(refetched).toBe(true)
    })
  })
})
