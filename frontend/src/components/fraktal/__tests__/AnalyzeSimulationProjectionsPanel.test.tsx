/** #472 — direct projection analysis panel on the simulation page. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { AnalyzeSimulationProjectionsPanel } from '../AnalyzeSimulationProjectionsPanel'

const mockTrigger = vi.fn()
const mockPoll = vi.fn()

vi.mock('@/lib/api', () => ({
  triggerAnalyzeSimulationProjections: (...a: unknown[]) => mockTrigger(...a),
  pollAnalyzeSimulationsStatus: (...a: unknown[]) => mockPoll(...a),
}))

describe('AnalyzeSimulationProjectionsPanel (#472)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('posts the grid config and links the created batch', async () => {
    mockTrigger.mockResolvedValue({ job_id: 'job-1', status: 'queued', total_views: 84 })
    mockPoll.mockResolvedValue({
      status: 'done',
      batches: [{ sim_id: 'sim-1', batch_id: 'batch-9', n_images: 84 }],
      failed_sims: [],
    })
    render(<AnalyzeSimulationProjectionsPanel projectId="proj-1" simulationId="sim-1" />)
    fireEvent.click(screen.getByRole('button', { name: /Run analysis/i }))

    await waitFor(() => expect(mockTrigger).toHaveBeenCalledTimes(1))
    expect(mockTrigger).toHaveBeenCalledWith('proj-1', 'sim-1', {
      mode: 'grid',
      config: { img_size: 512, az_step: 30, el_step: 30 },
      algorithm: 'granulated_2012',
    })
    await waitFor(() => expect(mockPoll).toHaveBeenCalled())
    const link = await screen.findByRole('link', { name: /Batch batch-9/ })
    expect(link.getAttribute('href')).toBe('/projects/proj-1/fraktal/batch/batch-9')
  })

  it('posts the points form when the grid definition is switched to points (#497)', async () => {
    mockTrigger.mockResolvedValue({ job_id: 'job-pts', status: 'queued', total_views: 32 })
    mockPoll.mockResolvedValue({ status: 'done', batches: [], failed_sims: [] })
    render(<AnalyzeSimulationProjectionsPanel projectId="proj-1" simulationId="sim-1" />)
    fireEvent.change(screen.getByLabelText('Grid definition'), {
      target: { value: 'points' },
    })
    fireEvent.change(screen.getByLabelText('Azimuth samples (n_az)'), {
      target: { value: '10' },
    })
    fireEvent.change(screen.getByLabelText('Elevation samples (n_el)'), {
      target: { value: '5' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Run analysis/i }))

    await waitFor(() => expect(mockTrigger).toHaveBeenCalledTimes(1))
    expect(mockTrigger).toHaveBeenCalledWith('proj-1', 'sim-1', {
      mode: 'grid',
      config: { img_size: 512, n_az: 10, n_el: 5 },
      algorithm: 'granulated_2012',
    })
  })

  it('clamps the point grid to the backend caps 360 x 181 (#497 JD A-001)', async () => {
    mockTrigger.mockResolvedValue({ job_id: 'job-cap', status: 'queued', total_views: 2 })
    mockPoll.mockResolvedValue({ status: 'done', batches: [], failed_sims: [] })
    render(<AnalyzeSimulationProjectionsPanel projectId="proj-1" simulationId="sim-1" />)
    fireEvent.change(screen.getByLabelText('Grid definition'), {
      target: { value: 'points' },
    })
    const nEl = screen.getByLabelText('Elevation samples (n_el)') as HTMLInputElement
    // 181 elevations is one point per whole degree over [-90, 90]; finer
    // grids collide on the whole-degree filenames the backend writes.
    expect(nEl.max).toBe('181')
    fireEvent.change(nEl, { target: { value: '400' } })
    fireEvent.change(screen.getByLabelText('Azimuth samples (n_az)'), {
      target: { value: '900' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Run analysis/i }))

    await waitFor(() => expect(mockTrigger).toHaveBeenCalledTimes(1))
    expect(mockTrigger).toHaveBeenCalledWith('proj-1', 'sim-1', {
      mode: 'grid',
      config: { img_size: 512, n_az: 360, n_el: 181 },
      algorithm: 'granulated_2012',
    })
  })

  it('uses the fibonacci config when selected', async () => {
    mockTrigger.mockResolvedValue({ job_id: 'job-2', status: 'queued', total_views: 50 })
    mockPoll.mockResolvedValue({ status: 'done', batches: [], failed_sims: [] })
    render(<AnalyzeSimulationProjectionsPanel projectId="proj-1" simulationId="sim-1" />)
    fireEvent.change(screen.getByLabelText('Projection sampling'), {
      target: { value: 'fibonacci' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Run analysis/i }))
    await waitFor(() => expect(mockTrigger).toHaveBeenCalledTimes(1))
    expect(mockTrigger).toHaveBeenCalledWith('proj-1', 'sim-1', {
      mode: 'fibonacci',
      config: { img_size: 512, n: 50 },
      algorithm: 'granulated_2012',
    })
  })

  it('passes an AbortSignal and aborts it on unmount (JD472-A-004)', async () => {
    mockTrigger.mockResolvedValue({ job_id: 'job-3', status: 'queued', total_views: 4 })
    let capturedSignal: AbortSignal | undefined
    mockPoll.mockImplementation(
      (_id: string, _cb: unknown, _i: number, _m: number, signal?: AbortSignal) => {
        capturedSignal = signal
        return new Promise(() => {})
      }
    )
    const { unmount } = render(
      <AnalyzeSimulationProjectionsPanel projectId="proj-1" simulationId="sim-1" />
    )
    fireEvent.click(screen.getByRole('button', { name: /Run analysis/i }))
    await waitFor(() => expect(mockPoll).toHaveBeenCalled())
    expect(capturedSignal?.aborted).toBe(false)
    unmount()
    expect(capturedSignal?.aborted).toBe(true)
  })

  it('shows the callout when the request fails', async () => {
    mockTrigger.mockRejectedValue(new Error('Simulation has no geometry data'))
    render(<AnalyzeSimulationProjectionsPanel projectId="proj-1" simulationId="sim-1" />)
    fireEvent.click(screen.getByRole('button', { name: /Run analysis/i }))
    expect(await screen.findByText('Simulation has no geometry data')).toBeTruthy()
  })
})
