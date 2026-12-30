/**
 * #511: "Run fractal estimators" — the study's 3D estimators after the fact,
 * with the estimator selection and `force`. The asynchronous run and the
 * tab come in the next slice.
 */
import { fireEvent, render, screen } from '@testing-library/react'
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
})
