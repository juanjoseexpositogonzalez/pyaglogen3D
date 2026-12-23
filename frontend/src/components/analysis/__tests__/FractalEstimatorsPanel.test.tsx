/**
 * #486 — what the panel owes the reader.
 *
 * The interesting cases here are the refusals. Phase 0 measured that with
 * the §7 defaults PH₀ needs ≳200 primaries and Ahlfors ≳300, so on the
 * everyday 100–150 particle run the honest answer is "no measurement, and
 * here is why". A dash or a zero in that spot would be a lie, and these
 * tests are what stops one from creeping in.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { FractalEstimatorsPanel } from '../FractalEstimatorsPanel'
import { simulationsApi, type FractalEstimatorsResult } from '@/lib/api'

vi.mock('@/lib/api', () => ({
  simulationsApi: { getFractalEstimators: vi.fn() },
}))

const getEstimators = vi.mocked(simulationsApi.getFractalEstimators)

const measured: FractalEstimatorsResult = {
  ph0: {
    measured: true,
    dimension: 1.942,
    dimension_stderr: 0.051,
    r2: 0.987,
    warnings: [],
    error: null,
  },
  ahlfors: {
    measured: true,
    Q: 1.873,
    slope_mean: 1.9,
    slope_std: 0.31,
    c: 0.42,
    C: 1.21,
    regularity_ratio: 2.88,
    n_centers_dropped: 3,
    warnings: [],
    error: null,
  },
  parameters: { m_min: 30, max_fraction: 0.2, min_count: 10, r_max_factor: 0.5 },
  defaults: true,
  n_centers: 512,
}

const refused: FractalEstimatorsResult = {
  ph0: {
    measured: false,
    dimension: null,
    dimension_stderr: null,
    r2: null,
    warnings: [],
    error:
      'ph0: fewer than 4 distinct m values between m_min and max_fraction*N — the cluster is too small for the PH₀ estimator (N=120)',
  },
  ahlfors: {
    measured: false,
    Q: null,
    slope_mean: null,
    slope_std: null,
    c: null,
    C: null,
    regularity_ratio: null,
    n_centers_dropped: null,
    warnings: [],
    error: 'ahlfors: no scale range (r_min=4.65 >= r_max/2=2.33)',
  },
  parameters: { m_min: 30, max_fraction: 0.2, min_count: 10, r_max_factor: 0.5 },
  defaults: true,
  n_centers: 120,
}

const panel = () => <FractalEstimatorsPanel projectId="p1" simulationId="s1" />

beforeEach(() => {
  getEstimators.mockReset()
})

describe('FractalEstimatorsPanel', () => {
  it('computes nothing until asked', () => {
    render(panel())
    expect(getEstimators).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: /calculate/i })).toBeTruthy()
  })

  it('shows both estimates, with the regularity ratio in the reading', async () => {
    getEstimators.mockResolvedValue(measured)
    render(panel())

    fireEvent.click(screen.getByRole('button', { name: /calculate/i }))

    await waitFor(() => expect(screen.getByTestId('estimator-results')).toBeTruthy())
    expect(screen.getByText(/1\.942/)).toBeTruthy()
    // The ratio decides whether to trust PH₀, so it must be on screen.
    expect(screen.getByText(/2\.88/)).toBeTruthy()
    expect(screen.getByText(/512/)).toBeTruthy()
  })

  it('says "no measurement" with the engine reason, never a dash or a zero', async () => {
    getEstimators.mockResolvedValue(refused)
    render(panel())

    fireEvent.click(screen.getByRole('button', { name: /calculate/i }))

    await waitFor(() => expect(screen.getByTestId('ph0-refusal')).toBeTruthy())
    expect(screen.getByTestId('ph0-refusal').textContent).toContain('fewer than 4 distinct m values')
    expect(screen.getByTestId('ahlfors-refusal').textContent).toContain('no scale range')
    expect(screen.queryByText(/^0\.000$/)).toBeNull()
  })

  it('warns when the numbers were taken off the validated defaults (D7)', async () => {
    getEstimators.mockResolvedValue({
      ...measured,
      parameters: { ...measured.parameters, m_min: 10 },
      defaults: false,
    })
    render(panel())

    fireEvent.click(screen.getByRole('button', { name: /calculate/i }))

    await waitFor(() =>
      expect(screen.getByText(/away from the validated defaults/i)).toBeTruthy()
    )
    // The kit gives `alert` to danger and `note` to warning; what matters is
    // that the reason reaches the reader beside the numbers.
    expect(screen.getByRole('note').textContent).toMatch(/monomer scale/i)
  })

  it('does not warn when the defaults were used', async () => {
    getEstimators.mockResolvedValue(measured)
    render(panel())

    fireEvent.click(screen.getByRole('button', { name: /calculate/i }))

    await waitFor(() => expect(screen.getByTestId('estimator-results')).toBeTruthy())
    expect(screen.queryByText(/away from the validated defaults/i)).toBeNull()
  })

  it('sends the parameters the reader changed', async () => {
    getEstimators.mockResolvedValue(measured)
    render(panel())

    fireEvent.click(screen.getByRole('button', { name: /advanced parameters/i }))
    fireEvent.change(screen.getByLabelText(/PH₀ m_min/i), { target: { value: '10' } })
    fireEvent.click(screen.getByRole('button', { name: /calculate/i }))

    await waitFor(() => expect(getEstimators).toHaveBeenCalled())
    expect(getEstimators.mock.calls[0][2]).toMatchObject({ m_min: 10 })
  })

  it('surfaces a failed request instead of staying silent', async () => {
    getEstimators.mockRejectedValue(new Error('Simulation has no geometry'))
    render(panel())

    fireEvent.click(screen.getByRole('button', { name: /calculate/i }))

    await waitFor(() =>
      expect(screen.getByText(/Simulation has no geometry/)).toBeTruthy()
    )
  })
})
