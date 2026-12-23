/**
 * #185 + #186 — the simulation detail's two load-time honesties.
 *
 * #185: a 404 and a 5xx are different truths, and the screen must say which
 * one it met — the record is gone (with the way back to the project) versus
 * the read failed (with a retry; the data is still there). The old single
 * "Failed to load simulation / It may not exist, or the backend is
 * unavailable" Callout answered neither.
 *
 * #186: `Simulation.metrics` is a JSONField, not a schema — the serializer
 * accepts any shape, and the page dereferenced `metrics.coordination.mean`
 * bare. A payload whose coordination is a scalar (or absent) killed the whole
 * screen; the fix reads defensively and renders the absence as an absent
 * measurement, not as a crash.
 *
 * Same mock pattern as the sibling page.test.tsx, with one difference that
 * is the point of #185: ApiError stays the REAL class (via importOriginal),
 * because the states are distinguished by its `status` — mocking it as a
 * bare Error subclass is exactly how a screen stops being able to tell a
 * 404 from a 5xx.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import React from 'react'

const mockUseProject = vi.fn()
const mockUseSimulation = vi.fn()
const mockUseSimulationGeometry = vi.fn()
const mockRefetch = vi.fn()
const mockPush = vi.fn()

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: mockPush, replace: vi.fn() }),
  usePathname: () => '/projects/p1/simulations/s1',
}))

vi.mock('next/link', () => ({
  default: ({
    children,
    href,
  }: {
    children: React.ReactNode
    href: string
  }) =>
    React.createElement(
      'a',
      {
        href,
        onClick: (event: React.MouseEvent) => {
          if (!event.defaultPrevented) mockPush(href)
        },
      },
      children,
    ),
}))

vi.mock('@/hooks/useProjects', () => ({
  useProject: () => mockUseProject(),
}))

vi.mock('@/hooks/useSimulations', () => ({
  useSimulation: () => mockUseSimulation(),
  useSimulationGeometry: () => mockUseSimulationGeometry(),
  useNeighborGraph: () => ({ data: null, isLoading: false }),
}))

// ApiError stays real: the 404/5xx distinction lives on its `status`.
vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    simulationsApi: {
      exportCsv: vi.fn(),
      cancel: vi.fn(),
      delete: vi.fn(),
      getProjection: vi.fn(),
      getProjectionBatch: vi.fn(),
      exportProjections: vi.fn(),
    },
  }
})

vi.mock('@/contexts/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'u1', email: 'demo@pyaglogen3d.dev' }, logout: vi.fn() }),
}))

vi.mock('@/components/banners/UnitConventionBanner', () => ({
  UnitConventionBanner: () => React.createElement('div', {}, 'Unit convention changed'),
}))

vi.mock('@/components/viewer3d/AgglomerateViewer', () => ({
  AgglomerateViewer: () => React.createElement('div', {}, 'viewer'),
}))

vi.mock('@/components/viewer3d/ViewerControls', () => ({
  ViewerControls: () => React.createElement('div', {}, 'viewer controls'),
}))

vi.mock('@/components/projection', () => ({
  ProjectionViewer: () => React.createElement('div', {}, 'projection viewer'),
  ProjectionControls: () => React.createElement('div', {}, 'projection controls'),
}))

vi.mock('@/components/topology', () => ({
  NeighborGraph: () => React.createElement('div', {}, 'neighbor graph'),
}))

vi.mock('@/components/charts', () => ({
  FractalPlot: () => React.createElement('div', {}, 'fractal plot'),
}))

vi.mock('@/components/analysis', () => ({
  BoxCountingAnalysis: () => React.createElement('div', {}, 'box counting widget'),
  FractalEstimatorsPanel: () => React.createElement('div', {}, 'ph0 and ahlfors widget'),
  LimitingCasesCard: () => React.createElement('div', {}, 'limiting cases widget'),
  OpticalPropertiesSection: () => React.createElement('div', {}, 'optical properties form'),
  LIMITING_CASES: [],
}))

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import { ApiError } from '@/lib/api'
import SimulationDetailPage from '../page'

/*
  #427: the page became a react-query consumer (the delete flow resets the
  list cache before going back), so its render needs a client — same fresh
  per-render client as the page's own test file. No assertion changes.
*/
const renderPage = () => {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    React.createElement(
      QueryClientProvider,
      { client: queryClient },
      React.createElement(SimulationDetailPage, {
        params: { id: 'p1', simId: 's1' },
      }),
    ),
  )
}

const simulation = (overrides: Record<string, unknown> = {}) => ({
  id: 's1',
  project: 'p1',
  name: 'Baseline run',
  algorithm: 'tunable_cc',
  status: 'completed',
  parameters: { primary_particle_diameter_nm: 50, n_particles: 1200 },
  seed: 42,
  metrics: {
    fractal_dimension: 1.8234,
    fractal_dimension_std: 0.0212,
    prefactor: 1.7,
    radius_of_gyration: 12,
    porosity: 0.4123,
    coordination: { mean: 2.345, std: 0.51 },
    anisotropy: 1.2,
    asphericity: 0.051,
    acylindricity: 0.024,
    principal_moments: [10.4, 20.9, 30.1] as [number, number, number],
    principal_axes: [
      [1, 0, 0],
      [0, 1, 0],
      [0, 0, 1],
    ] as [number, number, number][],
    rg_evolution: [1.0, 1.4, 2.0],
    rg_evolution_n: [1, 2, 3],
  },
  execution_time_ms: 28500,
  created_at: '2026-10-01T10:00:00Z',
  completed_at: '2026-10-01T10:00:28Z',
  ...overrides,
})

beforeEach(() => {
  vi.clearAllMocks()
  mockUseProject.mockReturnValue({ data: { id: 'p1', name: 'Project' }, isLoading: false })
  mockUseSimulationGeometry.mockReturnValue({ data: null, isLoading: false })
})

// ---------------------------------------------------------------------------
// #185 — a 404 and a 5xx are different states with different help
// ---------------------------------------------------------------------------

describe('the detail screen distinguishes a missing simulation from a failed read (#185)', () => {
  it('a 404 says the simulation is gone and offers the way back to the project', () => {
    mockUseSimulation.mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new ApiError('Not found.', 404),
      refetch: mockRefetch,
    })
    renderPage()

    const alert = screen.getByRole('alert')
    expect(alert.textContent).toMatch(/no longer exists|does not exist|was deleted/i)
    // The way back: a link to the project the URL names.
    const back = screen.getByRole('link', { name: /back to/i })
    expect(back.getAttribute('href')).toBe('/projects/p1')
    // A missing record does not advise retrying.
    expect(screen.queryByRole('button', { name: /retry|try again/i })).toBeNull()
    // And the branch says what happened instead of loading forever.
    expect(screen.queryByText(/loading simulation/i)).toBeNull()
  })

  it('a 5xx says the read failed, that the data is safe, and offers a retry', () => {
    mockUseSimulation.mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new ApiError('Service unavailable', 503),
      refetch: mockRefetch,
    })
    renderPage()

    const alert = screen.getByRole('alert')
    expect(alert.textContent).toMatch(/could not|failed/i)
    expect(alert.textContent).toMatch(/still there|safe|try again/i)
    const retry = screen.getByRole('button', { name: /retry|try again/i })
    fireEvent.click(retry)
    expect(mockRefetch).toHaveBeenCalledTimes(1)
  })

  it('a transport error (no status) is a failed read, not a vanished record', () => {
    mockUseSimulation.mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new Error('Network request failed'),
      refetch: mockRefetch,
    })
    renderPage()

    // A network failure must not claim the record is gone.
    expect(screen.queryByText(/no longer exists|does not exist/i)).toBeNull()
    expect(screen.getByRole('button', { name: /retry|try again/i })).toBeTruthy()
  })
})

// ---------------------------------------------------------------------------
// #186 — metrics.coordination is a JSONField, not a promise
// ---------------------------------------------------------------------------

describe('the detail screen reads coordination defensively (#186)', () => {
  it('a metrics blob whose coordination is a scalar renders the absence, not a crash', () => {
    // The exact shape the issue measured: `coordination_number: 3.4` seeded
    // instead of `coordination: { mean, std }`. The JSONField accepts it; the
    // old bare dereference killed the whole screen.
    mockUseSimulation.mockReturnValue({
      data: simulation({
        metrics: {
          fractal_dimension: 1.82,
          fractal_dimension_std: 0.02,
          prefactor: 1.4,
          radius_of_gyration: 12,
          porosity: 0.41,
          coordination_number: 3.4, // wrong shape on purpose — no coordination object
          anisotropy: 1.2,
          asphericity: 0.05,
          acylindricity: 0.02,
          principal_moments: [10.4, 20.9, 30.1],
          rg_evolution: [1, 2, 3],
        },
      }),
      isLoading: false,
      error: null,
      refetch: mockRefetch,
    })
    renderPage()

    // The screen survives, and the Coordination panel renders the absence
    // as the em dash `Num` owes a missing number — not a crash.
    expect(screen.getByText(/coordination number/i)).toBeTruthy()
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(1)
    // The rest of the page still renders.
    expect(screen.getByText(/baseline run/i)).toBeTruthy()
  })

  it('a well-formed coordination still renders its readings (no regression)', () => {
    mockUseSimulation.mockReturnValue({
      data: simulation(),
      isLoading: false,
      error: null,
      refetch: mockRefetch,
    })
    renderPage()

    expect(screen.getByText(/2\.35/)).toBeTruthy()
    expect(screen.getByText(/0\.51/)).toBeTruthy()
  })

  /*
    Round-1 rows JD-A-004/JD-B-001 of ledger 4771ef48: the ORIGINAL scalar
    witness never supplied a non-object coordination (the fixture omitted
    the key), and the guard checked only the container — a mean that is
    itself an object killed the screen via React's objects-are-not-a-child.
    Each case below is a shape the JSONField accepts; every one must render
    the absence, never a crash.
  */
  const coordinationShapeCases: Array<[string, unknown]> = [
    ['a bare scalar', 3.4],
    ['null', null],
    ['an empty object', {}],
    ['an object whose mean is itself an object', { mean: { v: 2.3 }, std: 0.5 }],
    ['an object whose mean is a string', { mean: '2.3', std: 0.5 }],
  ]
  coordinationShapeCases.forEach(([label, coordination]) => {
    it(`coordination that is ${label} renders the absence, not a crash`, () => {
      mockUseSimulation.mockReturnValue({
        data: simulation({
          metrics: {
            fractal_dimension: 1.82,
            fractal_dimension_std: 0.02,
            prefactor: 1.4,
            radius_of_gyration: 12,
            porosity: 0.41,
            ...(coordination === null ? {} : { coordination }),
            ...(coordination === null ? { coordination_number: 3.4 } : {}),
            anisotropy: 1.2,
            asphericity: 0.05,
            acylindricity: 0.02,
            principal_moments: [10.4, 20.9, 30.1],
            rg_evolution: [1, 2, 3],
          },
        }),
        isLoading: false,
        error: null,
        refetch: mockRefetch,
      })
      renderPage()

      // The screen survives and renders the rest of the page.
      expect(screen.getByText(/baseline run/i)).toBeTruthy()
      // The coordination panel renders the absence as em dashes.
      expect(screen.getByText(/coordination number/i)).toBeTruthy()
      expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(1)
    })
  })
})

// ---------------------------------------------------------------------------
// Round-1 rows of ledger 4771ef48 — the 403 truth and the background error
// ---------------------------------------------------------------------------

describe('the detail screen answers the ownership gate and keeps the live view on background errors', () => {
  it('a 403 says NO ACCESS, never that the record was deleted (JD-A-001)', () => {
    mockUseSimulation.mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new ApiError('Forbidden', 403),
      refetch: mockRefetch,
    })
    renderPage()

    const alert = screen.getByRole('alert')
    // Not yours is the truth — the row exists; the gate refused it.
    expect(alert.textContent).toMatch(/do not have access|cannot open|not yours/i)
    // It must NOT claim deletion (the row exists).
    expect(alert.textContent).not.toMatch(/deleted/i)
    // The way back is still the honest exit.
    const back = screen.getByRole('link', { name: /back to/i })
    expect(back.getAttribute('href')).toBe('/projects/p1')
    // And no retry: retrying the gate changes nothing.
    expect(screen.queryByRole('button', { name: /retry|try again/i })).toBeNull()
  })

  it('a background refetch failure with data in hand keeps the live view (JD-A-002)', () => {
    // The 2s poll during a running sim can fail transiently; the record
    // is already rendered. The old guard (error || !simulation) threw the
    // live view away and claimed the data was not here.
    mockUseSimulation.mockReturnValue({
      data: simulation({ status: 'running' }),
      isLoading: false,
      error: new ApiError('Network blip', 500),
      refetch: mockRefetch,
    })
    renderPage()

    // The run view stays: the identity is still on screen.
    expect(screen.getByText(/baseline run/i)).toBeTruthy()
    // And the failure screen did NOT replace it.
    expect(screen.queryByText(/could not be read/i)).toBeNull()
    expect(screen.queryByRole('button', { name: /try again/i })).toBeNull()
  })

  it('the 5xx branch never shows the loading message (JD-A-003)', () => {
    mockUseSimulation.mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new ApiError('Service unavailable', 503),
      refetch: mockRefetch,
    })
    renderPage()

    expect(screen.queryByText(/loading simulation/i)).toBeNull()
    expect(screen.getByRole('alert')).toBeTruthy()
  })
})
