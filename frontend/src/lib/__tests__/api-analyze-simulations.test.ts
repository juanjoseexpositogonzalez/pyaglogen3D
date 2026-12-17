/**
 * #456 — api client for the direct simulation FRAKTAL analysis.
 *
 * Covers: the 202 queued response, the DRF detail error, the poll loop
 * (processing -> done with batches), the failed status, a non-ok status
 * response, and the maxWait timeout. `global.fetch` is stubbed; with a clean
 * localStorage `authFetch` is a pass-through.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  pollAnalyzeSimulationsStatus,
  triggerAnalyzeSimulations,
} from '@/lib/api'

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
    blob: async () => new Blob([JSON.stringify(body)]),
  } as unknown as Response
}

describe('triggerAnalyzeSimulations (#456)', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    global.fetch = vi.fn()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('returns the queued job from a 202 and posts to the study endpoint', async () => {
    ;(global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue(
      jsonResponse(202, {
        job_id: 'job-1',
        status: 'queued',
        total_sims: 1,
        total_images: 4,
      })
    )
    const res = await triggerAnalyzeSimulations('proj-1', 'study-1', {
      simulation_ids: ['sim-1'],
      mode: 'fibonacci',
      config: { n: 4, img_size: 64 },
    })
    expect(res.job_id).toBe('job-1')
    const [url, init] = (global.fetch as ReturnType<typeof vi.fn>).mock.calls[0]
    expect(String(url)).toContain(
      '/projects/proj-1/studies/study-1/fraktal/analyze-simulations/'
    )
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body)).toEqual({
      simulation_ids: ['sim-1'],
      mode: 'fibonacci',
      config: { n: 4, img_size: 64 },
    })
  })

  it('surfaces the DRF detail on a 400', async () => {
    ;(global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue(
      jsonResponse(400, {
        detail: 'Some simulation_ids do not belong to study study-1',
      })
    )
    await expect(
      triggerAnalyzeSimulations('proj-1', 'study-1', {
        simulation_ids: ['x'],
        mode: 'grid',
      })
    ).rejects.toMatchObject({
      message: 'Some simulation_ids do not belong to study study-1',
      status: 400,
    })
  })
})

describe('pollAnalyzeSimulationsStatus (#456)', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    global.fetch = vi.fn()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('polls processing until done and returns the outcome', async () => {
    ;(global.fetch as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce(
        jsonResponse(200, {
          status: 'processing',
          progress: 0.5,
          current: 1,
          total: 2,
          stage: 'analyzing',
        })
      )
      .mockResolvedValueOnce(
        jsonResponse(200, {
          status: 'done',
          batches: [{ sim_id: 'sim-1', batch_id: 'b-1', n_images: 4 }],
          failed_sims: [],
          total_sims: 1,
          successful_sims: 1,
        })
      )
    const seen: number[] = []
    const out = await pollAnalyzeSimulationsStatus(
      'job-1',
      (_p, current) => seen.push(current),
      1
    )
    expect(out.batches?.[0]?.batch_id).toBe('b-1')
    expect(seen).toEqual([1])
  })

  it('rejects with the backend error when the status is failed', async () => {
    ;(global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue(
      jsonResponse(200, { status: 'failed', error: 'worker died' })
    )
    await expect(pollAnalyzeSimulationsStatus('job-1', undefined, 1)).rejects.toMatchObject({
      message: 'worker died',
    })
  })

  it('rejects when the status endpoint returns a non-ok response', async () => {
    ;(global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue(
      jsonResponse(500, {})
    )
    await expect(pollAnalyzeSimulationsStatus('job-1', undefined, 1)).rejects.toMatchObject({
      status: 500,
    })
  })

  it('times out when the job never finishes', async () => {
    ;(global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue(
      jsonResponse(200, { status: 'processing', progress: 0.1, current: 1, total: 2 })
    )
    await expect(
      pollAnalyzeSimulationsStatus('job-1', undefined, 1, 5)
    ).rejects.toMatchObject({ status: 408 })
  })

  it('rejects when the signal is already aborted', async () => {
    const controller = new AbortController()
    controller.abort()
    await expect(
      pollAnalyzeSimulationsStatus('job-1', undefined, 1, 1000, controller.signal)
    ).rejects.toMatchObject({ status: 499 })
    expect(global.fetch).not.toHaveBeenCalled()
  })
})
