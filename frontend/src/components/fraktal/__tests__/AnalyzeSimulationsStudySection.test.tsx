/**
 * #456 — AnalyzeSimulationsStudySection: study picker + panel wiring.
 *
 * Covers: the zero-studies notice, the studies-list error, loading a study's
 * results and rendering the panel for its completed simulations, the empty
 * state ("no completed simulations") and the results-fetch error.
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import { AnalyzeSimulationsStudySection } from '../AnalyzeSimulationsStudySection'

const mockList = vi.fn()
const mockGetResults = vi.fn()

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api')
  return {
    ...actual,
    studiesApi: {
      ...actual.studiesApi,
      list: (...args: unknown[]) => mockList(...args),
      getResults: (...args: unknown[]) => mockGetResults(...args),
    },
  }
})

function renderSection() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <AnalyzeSimulationsStudySection projectId="proj-1" />
    </QueryClientProvider>
  )
}

describe('AnalyzeSimulationsStudySection (#456)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('tells the user when the project has no studies', async () => {
    mockList.mockResolvedValue({ results: [] })
    renderSection()
    expect(await screen.findByText('This project has no studies yet.')).toBeTruthy()
  })

  it('shows a danger callout when the study list fails', async () => {
    mockList.mockRejectedValue(new Error('boom'))
    renderSection()
    expect(await screen.findByText('Could not load studies.')).toBeTruthy()
  })

  it('loads the study results and renders the panel for completed sims', async () => {
    mockList.mockResolvedValue({
      results: [{ id: 's1', name: 'Soot sweep' }],
    })
    mockGetResults.mockResolvedValue({
      study_id: 's1',
      parameters: {},
      parameter_grid: {},
      base_parameters: {},
      results: [
        { simulation_id: 'sim-1', status: 'completed', parameters: {} },
        { simulation_id: 'sim-2', status: 'failed', parameters: {} },
      ],
    })
    renderSection()

    const select = await screen.findByLabelText('Study')
    await waitFor(() => {
      expect(select.querySelectorAll('option').length).toBe(2)
    })
    const { fireEvent } = await import('@testing-library/react')
    fireEvent.change(select, { target: { value: 's1' } })

    expect(await screen.findByText('Analyze simulations directly')).toBeTruthy()
    expect(mockGetResults).toHaveBeenCalledWith('proj-1', 's1')
    // Only the completed simulation is offered.
    expect(screen.getByText(/1 of 1 selected|0 of 1 selected/)).toBeTruthy()
  })

  it('says so when the study has no completed simulations', async () => {
    mockList.mockResolvedValue({ results: [{ id: 's1', name: 'Soot' }] })
    mockGetResults.mockResolvedValue({
      study_id: 's1',
      parameters: {},
      parameter_grid: {},
      base_parameters: {},
      results: [{ simulation_id: 'sim-1', status: 'running', parameters: {} }],
    })
    renderSection()

    const select = await screen.findByLabelText('Study')
    await waitFor(() => {
      expect(select.querySelectorAll('option').length).toBe(2)
    })
    const { fireEvent } = await import('@testing-library/react')
    fireEvent.change(select, { target: { value: 's1' } })

    expect(
      await screen.findByText('This study has no completed simulations yet.')
    ).toBeTruthy()
  })

  it('shows a danger callout when the study results fail', async () => {
    mockList.mockResolvedValue({ results: [{ id: 's1', name: 'Soot' }] })
    mockGetResults.mockRejectedValue(new Error('500'))
    renderSection()

    const select = await screen.findByLabelText('Study')
    await waitFor(() => {
      expect(select.querySelectorAll('option').length).toBe(2)
    })
    const { fireEvent } = await import('@testing-library/react')
    fireEvent.change(select, { target: { value: 's1' } })

    expect(
      await screen.findByText("Could not load the study's simulations.")
    ).toBeTruthy()
  })
})
