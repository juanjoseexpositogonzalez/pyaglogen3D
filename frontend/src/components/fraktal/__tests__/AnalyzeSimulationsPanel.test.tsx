import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { AnalyzeSimulationsPanel } from '../AnalyzeSimulationsPanel'

const mockTrigger = vi.fn()
const mockPoll = vi.fn()

vi.mock('@/lib/api', () => ({
  triggerAnalyzeSimulations: (...args: unknown[]) => mockTrigger(...args),
  pollAnalyzeSimulationsStatus: (...args: unknown[]) => mockPoll(...args),
}))

const sims = [
  { id: 'sim-1', name: 'Sim A' },
  { id: 'sim-2', name: 'Sim B' },
]

function renderPanel() {
  return render(
    <AnalyzeSimulationsPanel projectId="proj-1" studyId="study-1" simulations={sims} />
  )
}

describe('AnalyzeSimulationsPanel (#456)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('lists the simulations and keeps the run disabled until one is selected', () => {
    renderPanel()
    expect(screen.getByText('Sim A')).toBeTruthy()
    expect(screen.getByText('Sim B')).toBeTruthy()
    expect(screen.getByText('0 of 2 selected')).toBeTruthy()
    const button = screen.getByRole('button', { name: /Analyze simulations/i })
    expect((button as HTMLButtonElement).disabled).toBe(true)

    fireEvent.click(screen.getByLabelText('Select Sim A'))
    expect(screen.getByText('1 of 2 selected')).toBeTruthy()
    expect((button as HTMLButtonElement).disabled).toBe(false)
  })

  it('posts the grid config and renders the created batches', async () => {
    mockTrigger.mockResolvedValue({
      job_id: 'job-1',
      status: 'queued',
      total_sims: 1,
      total_images: 84,
    })
    mockPoll.mockResolvedValue({
      status: 'done',
      batches: [{ sim_id: 'sim-1', batch_id: 'batch-abc', n_images: 84 }],
      failed_sims: [],
      total_sims: 1,
      successful_sims: 1,
    })

    renderPanel()
    fireEvent.click(screen.getByLabelText('Select Sim A'))
    fireEvent.click(screen.getByRole('button', { name: /Analyze simulations/i }))

    await waitFor(() => expect(mockTrigger).toHaveBeenCalledTimes(1))
    expect(mockTrigger).toHaveBeenCalledWith('proj-1', 'study-1', {
      simulation_ids: ['sim-1'],
      mode: 'grid',
      config: { img_size: 512, az_step: 30, el_step: 30 },
      algorithm: 'granulated_2012',
    })

    await waitFor(() => expect(mockPoll).toHaveBeenCalledWith('job-1', expect.any(Function)))
    expect(await screen.findByText(/1 batch created/)).toBeTruthy()
    const link = screen.getByRole('link', { name: /Batch batch-abc/ })
    expect(link.getAttribute('href')).toBe('/projects/proj-1/fraktal/batch/batch-abc')
    expect(screen.getByText('(84 images)')).toBeTruthy()
  })

  it('uses the fibonacci config when that sampling is selected', async () => {
    mockTrigger.mockResolvedValue({ job_id: 'job-2', status: 'queued' })
    mockPoll.mockResolvedValue({ status: 'done', batches: [], failed_sims: [] })

    renderPanel()
    fireEvent.change(screen.getByLabelText('Projection sampling'), {
      target: { value: 'fibonacci' },
    })
    fireEvent.change(screen.getByLabelText('Number of directions (n)'), {
      target: { value: '12' },
    })
    fireEvent.click(screen.getByLabelText('Select Sim B'))
    fireEvent.click(screen.getByRole('button', { name: /Analyze simulations/i }))

    await waitFor(() => expect(mockTrigger).toHaveBeenCalledTimes(1))
    expect(mockTrigger).toHaveBeenCalledWith('proj-1', 'study-1', {
      simulation_ids: ['sim-2'],
      mode: 'fibonacci',
      config: { img_size: 512, n: 12 },
      algorithm: 'granulated_2012',
    })
  })

  it('shows the callout when the request fails', async () => {
    mockTrigger.mockRejectedValue(new Error('Too many projections requested'))
    renderPanel()
    fireEvent.click(screen.getByLabelText('Select Sim A'))
    fireEvent.click(screen.getByRole('button', { name: /Analyze simulations/i }))

    expect(await screen.findByText('Too many projections requested')).toBeTruthy()
  })

  it('renders failed simulations from the outcome', async () => {
    mockTrigger.mockResolvedValue({ job_id: 'job-3', status: 'queued' })
    mockPoll.mockResolvedValue({
      status: 'done',
      batches: [{ sim_id: 'sim-1', batch_id: 'b1', n_images: 4 }],
      failed_sims: [{ sim_id: 'sim-2', error: 'Simulation has no geometry data' }],
    })

    renderPanel()
    fireEvent.click(screen.getByLabelText('Select Sim A'))
    fireEvent.click(screen.getByLabelText('Select Sim B'))
    fireEvent.click(screen.getByRole('button', { name: /Analyze simulations/i }))

    expect(
      await screen.findByText(/sim-2: Simulation has no geometry data/)
    ).toBeTruthy()
  })
})
