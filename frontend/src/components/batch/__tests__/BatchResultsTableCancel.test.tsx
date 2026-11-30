/**
 * #379 slice 2 — the study-level box-counting cancel, wired.
 *
 * Slice 1 added the endpoint; these witnesses pin the client contract:
 *
 * - `studiesApi.cancelBoxCounting` posts the cancel route and returns the
 *   retired task id (200) or the 409 no-run-in-flight state;
 * - the poller treats a 404 from the retired id as the CANCELLATION
 *   confirmation — slice 1's cleanup clears the ownership records, so the
 *   status route fails its ownership gate closed. A 404 after a cancel is
 *   terminal, never an error to retry (and never an endless `processing`);
 * - the results table offers a Cancel control while an async run polls,
 *   and none when nothing runs.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { ApiError, studiesApi, pollBoxCountingJobStatus } from '@/lib/api'
import { BatchResultsTable } from '@/components/batch/BatchResultsTable'
import type { ParametricStudyResults } from '@/lib/types'

const jsonResponse = (status: number, body: unknown = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })

// ---------------------------------------------------------------------------
// The API method
// ---------------------------------------------------------------------------

describe('studiesApi.cancelBoxCounting (#379)', () => {
  beforeEach(() => {
    global.fetch = vi.fn()
  })
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('posts the cancel route and returns the retired task id', async () => {
    const fetchMock = global.fetch as ReturnType<typeof vi.fn>
    fetchMock.mockResolvedValue(
      jsonResponse(200, { status: 'cancelled', task_id: 'task-x' }),
    )

    const result = await studiesApi.cancelBoxCounting('p1', 's1')

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('/projects/p1/studies/s1/run-box-counting/cancel/'),
      expect.anything(),
    )
    expect(result).toEqual({ status: 'cancelled', task_id: 'task-x' })
  })

  it('a 409 (no run in flight) surfaces as an ApiError the caller can show', async () => {
    const fetchMock = global.fetch as ReturnType<typeof vi.fn>
    fetchMock.mockResolvedValue(
      jsonResponse(409, {
        detail: 'No box-counting run is in flight for this study',
      }),
    )

    await expect(studiesApi.cancelBoxCounting('p1', 's1')).rejects.toBeInstanceOf(
      ApiError,
    )
    await expect(studiesApi.cancelBoxCounting('p1', 's1')).rejects.toMatchObject({
      status: 409,
    })
  })
})

// ---------------------------------------------------------------------------
// The poller: a 404 from the retired id is the cancellation confirmation
// ---------------------------------------------------------------------------

describe('pollBoxCountingJobStatus treats 404 as cancelled (#379)', () => {
  beforeEach(() => {
    global.fetch = vi.fn()
  })
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('resolves with a cancelled payload when the retired id 404s and the caller opted in', async () => {
    // Slice 1's cleanup clears the ownership records; the status route's
    // ownership gate then fails closed → 404. For the call site that wired
    // the cancel (opt-in), that 404 is the confirmation the user asked for.
    const fetchMock = global.fetch as ReturnType<typeof vi.fn>
    fetchMock.mockResolvedValue(jsonResponse(404, { detail: 'Not found.' }))

    const final = await pollBoxCountingJobStatus('p1', 's1', 'task-retired', {
      mapNotFoundToCancelled: true,
    })

    expect(final.status).toBe('cancelled')
  })

  it('a 404 WITHOUT the opt-in still throws — other consumers see real errors (JD-A-003/JD-B-002)', async () => {
    // FractalAnalysisTab polls with no cancel wired: a 404 there is a study
    // deleted, a session lost, a backend read failure — never a cancellation.
    // Resolving it as cancelled would report failed runs as successful.
    const fetchMock = global.fetch as ReturnType<typeof vi.fn>
    fetchMock.mockResolvedValue(jsonResponse(404, { detail: 'Not found.' }))

    await expect(
      pollBoxCountingJobStatus('p1', 's1', 'task-gone'),
    ).rejects.toBeInstanceOf(ApiError)
  })

  it('a non-404 HTTP failure still throws after the cancel mapping was added (JD-A-004/JD-B-004)', async () => {
    const fetchMock = global.fetch as ReturnType<typeof vi.fn>
    fetchMock.mockResolvedValue(jsonResponse(500, { detail: 'boom' }))

    await expect(
      pollBoxCountingJobStatus('p1', 's1', 'task-err', {
        mapNotFoundToCancelled: true,
      }),
    ).rejects.toMatchObject({ status: 500 })
  })

  it('still stops on done/failed as before (no regression)', async () => {
    const fetchMock = global.fetch as ReturnType<typeof vi.fn>
    fetchMock.mockResolvedValue(
      jsonResponse(200, {
        status: 'done',
        progress: 1,
        current: 5,
        total: 5,
      }),
    )

    const final = await pollBoxCountingJobStatus('p1', 's1', 'task-ok')

    expect(final.status).toBe('done')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})

// ---------------------------------------------------------------------------
// The results table: a Cancel control while an async run polls
// ---------------------------------------------------------------------------

const studyResults = (): ParametricStudyResults =>
  ({
    study_id: 's1',
    name: 'Study',
    description: null,
    base_algorithm: 'tunable_cc',
    base_parameters: {},
    parameter_grid: {},
    seeds_per_combination: 1,
    status: 'completed',
    progress: {
      total: 5,
      completed: 5,
      running: 0,
      queued: 0,
      failed: 0,
      pending: 0,
    },
    results: [],
  }) as unknown as ParametricStudyResults

describe('BatchResultsTable cancel control (#379)', () => {
  it('renders a Cancel control while an async run polls', () => {
    render(
      <BatchResultsTable
        data={studyResults()}
        projectId="p1"
        onExport={vi.fn()}
        onRefresh={vi.fn()}
        onRunBoxCounting={vi.fn()}
        isExporting={false}
        isRunningBoxCounting
        onCancelBoxCounting={vi.fn()}
        isCancellingBoxCounting={false}
      />,
    )

    expect(
      screen.getByRole('button', { name: /cancel box-counting/i }),
    ).toBeDefined()
  })

  it('calls the cancel handler when clicked', () => {
    const onCancel = vi.fn()
    render(
      <BatchResultsTable
        data={studyResults()}
        projectId="p1"
        onExport={vi.fn()}
        onRefresh={vi.fn()}
        onRunBoxCounting={vi.fn()}
        isExporting={false}
        isRunningBoxCounting
        onCancelBoxCounting={onCancel}
        isCancellingBoxCounting={false}
      />,
    )

    fireEvent.click(
      screen.getByRole('button', { name: /cancel box-counting/i }),
    )
    expect(onCancel).toHaveBeenCalledTimes(1)
  })

  it('no cancel control when nothing is running', () => {
    render(
      <BatchResultsTable
        data={studyResults()}
        projectId="p1"
        onExport={vi.fn()}
        onRefresh={vi.fn()}
        onRunBoxCounting={vi.fn()}
        isExporting={false}
        isRunningBoxCounting={false}
      />,
    )

    expect(screen.queryByRole('button', { name: /cancel box-counting/i })).toBeNull()
  })
})
