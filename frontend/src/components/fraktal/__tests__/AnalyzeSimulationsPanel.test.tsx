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

    await waitFor(() =>
      expect(mockPoll).toHaveBeenCalledWith(
        'job-1',
        expect.any(Function),
        2000,
        60 * 60 * 1000,
        expect.any(AbortSignal)
      )
    )
    expect(await screen.findByText(/1 batch created/)).toBeTruthy()
    const link = screen.getByRole('link', { name: /Batch batch-abc/ })
    expect(link.getAttribute('href')).toBe('/projects/proj-1/fraktal/batch/batch-abc')
    expect(screen.getByText('(sim sim-1, 84 images)')).toBeTruthy()
  })

  it('posts the points form when the grid definition is switched to points (#497)', async () => {
    mockTrigger.mockResolvedValue({ job_id: 'job-points', status: 'queued' })
    mockPoll.mockResolvedValue({ status: 'done', batches: [], failed_sims: [] })

    renderPanel()
    fireEvent.change(screen.getByLabelText('Grid definition'), {
      target: { value: 'points' },
    })
    fireEvent.change(screen.getByLabelText('Azimuth samples (n_az)'), {
      target: { value: '8' },
    })
    fireEvent.change(screen.getByLabelText('Elevation samples (n_el)'), {
      target: { value: '4' },
    })
    fireEvent.click(screen.getByLabelText('Select Sim A'))
    fireEvent.click(screen.getByRole('button', { name: /Analyze simulations/i }))

    await waitFor(() => expect(mockTrigger).toHaveBeenCalledTimes(1))
    expect(mockTrigger).toHaveBeenCalledWith('proj-1', 'study-1', {
      simulation_ids: ['sim-1'],
      mode: 'grid',
      config: { img_size: 512, n_az: 8, n_el: 4 },
      algorithm: 'granulated_2012',
    })
  })

  it('clamps the point grid to the backend caps 360 x 181 (#497 JD A-001)', async () => {
    mockTrigger.mockResolvedValue({ job_id: 'job-cap', status: 'queued' })
    mockPoll.mockResolvedValue({ status: 'done', batches: [], failed_sims: [] })

    renderPanel()
    fireEvent.change(screen.getByLabelText('Grid definition'), {
      target: { value: 'points' },
    })
    const nEl = screen.getByLabelText('Elevation samples (n_el)') as HTMLInputElement
    // 181 elevations is one point per whole degree over [-90, 90]; finer
    // grids collide on the whole-degree filenames the backend writes.
    expect(nEl.max).toBe('181')
    fireEvent.change(screen.getByLabelText('Azimuth samples (n_az)'), {
      target: { value: '900' },
    })
    // n_el stays small so the clamped grid (360*(4-2)+2 = 722) remains under
    // this panel's own 2000-image cap; the n_el clamp itself is covered in
    // AnalyzeSimulationProjectionsPanel, which has no such cap.
    fireEvent.change(nEl, { target: { value: '4' } })
    fireEvent.click(screen.getByLabelText('Select Sim A'))
    fireEvent.click(screen.getByRole('button', { name: /Analyze simulations/i }))

    await waitFor(() => expect(mockTrigger).toHaveBeenCalledTimes(1))
    expect(mockTrigger).toHaveBeenCalledWith('proj-1', 'study-1', {
      simulation_ids: ['sim-1'],
      mode: 'grid',
      config: { img_size: 512, n_az: 360, n_el: 4 },
      algorithm: 'granulated_2012',
    })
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

  it('renders a synchronous 200 outcome without polling', async () => {
    mockTrigger.mockResolvedValue({
      status: 'done',
      batches: [{ sim_id: 'sim-1', batch_id: 'sync-batch', n_images: 4 }],
      failed_sims: [],
      total_sims: 1,
      successful_sims: 1,
    })
    renderPanel()
    fireEvent.click(screen.getByLabelText('Select Sim A'))
    fireEvent.click(screen.getByRole('button', { name: /Analyze simulations/i }))

    expect(await screen.findByText(/1 batch created/)).toBeTruthy()
    expect(mockPoll).not.toHaveBeenCalled()
    expect(
      screen.getByRole('link', { name: /Batch sync-batch/ }).getAttribute('href')
    ).toBe('/projects/proj-1/fraktal/batch/sync-batch')
  })

  it('shows the callout when the poll fails', async () => {
    mockTrigger.mockResolvedValue({ job_id: 'job-9', status: 'queued' })
    mockPoll.mockRejectedValue(new Error('worker died'))
    renderPanel()
    fireEvent.click(screen.getByLabelText('Select Sim A'))
    fireEvent.click(screen.getByRole('button', { name: /Analyze simulations/i }))

    expect(await screen.findByText('worker died')).toBeTruthy()
  })

  it('blocks the run client-side when the caps are exceeded', () => {
    // az_step=1 + el_step=180 → 720 views/sim; 3 sims → 2160 > 2000 cap.
    const many = [
      { id: 'sim-1', name: 'Sim A' },
      { id: 'sim-2', name: 'Sim B' },
      { id: 'sim-3', name: 'Sim C' },
    ]
    render(
      <AnalyzeSimulationsPanel projectId="proj-1" studyId="study-1" simulations={many} />
    )
    fireEvent.change(screen.getByLabelText('Az step (°)'), { target: { value: '1' } })
    fireEvent.change(screen.getByLabelText('El step (°)'), { target: { value: '180' } })
    fireEvent.click(screen.getByRole('button', { name: /Select all/i }))

    expect(screen.getByText(/Too many projections requested \(2160 > 2000\)/)).toBeTruthy()
    const button = screen.getByRole('button', { name: /Analyze simulations/i })
    expect((button as HTMLButtonElement).disabled).toBe(true)
  })

  it('clears the selection when the study changes', () => {
    const { rerender } = renderPanel()
    fireEvent.click(screen.getByLabelText('Select Sim A'))
    expect(screen.getByText('1 of 2 selected')).toBeTruthy()

    rerender(
      <AnalyzeSimulationsPanel
        projectId="proj-1"
        studyId="study-2"
        simulations={[
          { id: 'sim-9', name: 'Sim Z' },
          { id: 'sim-10', name: 'Sim Y' },
        ]}
      />
    )
    expect(screen.getByText('0 of 2 selected')).toBeTruthy()
    const button = screen.getByRole('button', { name: /Analyze simulations/i })
    expect((button as HTMLButtonElement).disabled).toBe(true)
  })

  it('counts the backend view rings for a large el_step (no false cap block)', () => {
    // az_step=15 → 24 rings; el_step=300 → 1 ring (-90 only) → 24 views/sim.
    // 45 sims → 1080 images <= 2000: must stay enabled (JD2-B-001).
    const many = Array.from({ length: 45 }, (_, i) => ({
      id: `sim-${i}`,
      name: `Sim ${i}`,
    }))
    render(
      <AnalyzeSimulationsPanel projectId="proj-1" studyId="study-1" simulations={many} />
    )
    fireEvent.change(screen.getByLabelText('Az step (°)'), { target: { value: '15' } })
    fireEvent.change(screen.getByLabelText('El step (°)'), { target: { value: '300' } })
    fireEvent.click(screen.getByRole('button', { name: /Select all/i }))

    expect(screen.queryByText(/Too many projections requested/)).toBeNull()
    const button = screen.getByRole('button', { name: /Analyze simulations/i })
    expect((button as HTMLButtonElement).disabled).toBe(false)
  })

  it('prunes selected ids that leave the list under the same study', () => {
    const { rerender } = renderPanel()
    fireEvent.click(screen.getByLabelText('Select Sim A'))
    fireEvent.click(screen.getByLabelText('Select Sim B'))
    expect(screen.getByText('2 of 2 selected')).toBeTruthy()

    rerender(
      <AnalyzeSimulationsPanel
        projectId="proj-1"
        studyId="study-1"
        simulations={[{ id: 'sim-2', name: 'Sim B' }]}
      />
    )
    expect(screen.getByText('1 of 1 selected')).toBeTruthy()
    expect(
      (screen.getByRole('button', { name: /Analyze simulations/i }) as HTMLButtonElement)
        .disabled
    ).toBe(false)
  })

  it('aborts the poll on unmount', async () => {
    mockTrigger.mockResolvedValue({ job_id: 'job-x', status: 'queued' })
    let capturedSignal: AbortSignal | undefined
    mockPoll.mockImplementation(
      (_id: string, _cb: unknown, _i: number, _m: number, signal?: AbortSignal) => {
        capturedSignal = signal
        return new Promise(() => {})
      }
    )
    const { unmount } = renderPanel()
    fireEvent.click(screen.getByLabelText('Select Sim A'))
    fireEvent.click(screen.getByRole('button', { name: /Analyze simulations/i }))
    await waitFor(() => expect(mockPoll).toHaveBeenCalled())
    expect(capturedSignal?.aborted).toBe(false)
    unmount()
    expect(capturedSignal?.aborted).toBe(true)
  })

  it('analyzes the whole study without a selection, skipping what is done (#512)', async () => {
    mockTrigger.mockResolvedValue({ status: 'done', total_sims: 0, skipped: 2, batches: [], failed_sims: [] })
    renderPanel()

    fireEvent.click(screen.getByLabelText(/every completed simulation of the study/i))
    const button = screen.getByRole('button', { name: /Analyze simulations/i })
    expect((button as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(button)

    await waitFor(() => expect(mockTrigger).toHaveBeenCalledTimes(1))
    expect(mockTrigger).toHaveBeenCalledWith('proj-1', 'study-1', {
      simulation_ids: 'all',
      mode: 'grid',
      config: { img_size: 512, az_step: 30, el_step: 30 },
      algorithm: 'granulated_2012',
    })
    expect(await screen.findByText(/2 skipped \(already analyzed\)/)).toBeTruthy()
  })

  it('re-analyzes the whole study with force (#512)', async () => {
    mockTrigger.mockResolvedValue({ status: 'done', total_sims: 0, skipped: 0, batches: [], failed_sims: [] })
    renderPanel()

    fireEvent.click(screen.getByLabelText(/every completed simulation of the study/i))
    fireEvent.click(screen.getByLabelText(/re-analyze simulations already analyzed/i))
    fireEvent.click(screen.getByRole('button', { name: /Analyze simulations/i }))

    await waitFor(() => expect(mockTrigger).toHaveBeenCalledTimes(1))
    expect(mockTrigger.mock.calls[0][2]).toMatchObject({ simulation_ids: 'all', force: true })
  })
})
