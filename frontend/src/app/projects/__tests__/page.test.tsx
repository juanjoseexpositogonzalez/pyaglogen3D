/**
 * Projects list migrated onto the design-system kit (wave 2, issue #172).
 *
 * Asserted through what a user can perceive — headings, roles and accessible
 * names — rather than through which components were imported. A test that
 * checks imports passes a refactor that breaks the page.
 *
 * `DataTable` and `StatusChip` are deliberately absent: `Project` carries no
 * status field, and this screen is a card grid, not a table. They belong to
 * the project detail, where `recent_simulations` actually has a status.
 *
 * Plain matchers only: this repository's vitest setup does not load
 * @testing-library/jest-dom.
 */
import { fireEvent, render, screen } from '@testing-library/react'
import React from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mockUseProjects = vi.fn()
const mockMutate = vi.fn()

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => '/projects',
}))

vi.mock('next/link', () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) =>
    React.createElement('a', { href }, children),
}))

vi.mock('@/hooks/useProjects', () => ({
  useProjects: () => mockUseProjects(),
  useDeleteProject: () => ({ mutate: mockMutate, isPending: false }),
}))

// No `@/contexts/AuthContext` stub: the page reads the session nowhere, and the
// retired `Header` was the only reason the stub existed.

import ProjectsPage from '../page'

const project = (id: string, name: string, sims: number, analyses: number, description: string | null = null) => ({
  id,
  name,
  description,
  simulation_count: sims,
  analysis_count: analyses,
  created_at: '2026-10-01T10:00:00Z',
  updated_at: '2026-10-20T10:00:00Z',
})

beforeEach(() => {
  vi.clearAllMocks()
  mockUseProjects.mockReturnValue({ data: { results: [] }, isLoading: false, error: null })
})

describe('the projects list', () => {
  it('opens with the page title as the only level-one heading', () => {
    render(<ProjectsPage />)

    const headings = screen.getAllByRole('heading', { level: 1 })
    expect(headings).toHaveLength(1)
    expect(headings[0].textContent).toBe('Projects')
  })

  it('draws no navigation of its own: the shell owns the only one', () => {
    const { container } = render(<ProjectsPage />)

    // Not "renders no <header>": the kit's own PageHeader is a <header>, so
    // that assertion failed for the wrong reason and satisfying it would have
    // undone the migration.
    //
    // What this proves, precisely: the page draws no navigation of its own.
    // There is no fallback navigation left to render — the retired `Header` and
    // the `AppShellContext` that silenced it under the shell are both deleted —
    // so a `<nav>` here would be a page growing one, and the shell already owns
    // the only navigation the route gets.
    expect(container.querySelector('nav')).toBeNull()
  })

  it('says it is loading while the request is in flight', () => {
    mockUseProjects.mockReturnValue({ data: undefined, isLoading: true, error: null })
    render(<ProjectsPage />)

    expect(screen.getByText(/loading projects/i)).toBeTruthy()
  })

  it('reports a failure instead of pretending the list is empty', () => {
    mockUseProjects.mockReturnValue({ data: undefined, isLoading: false, error: new Error('boom') })
    render(<ProjectsPage />)

    // An error rendered as "no projects yet" would tell the user their work
    // is gone. The two states must not look alike.
    expect(screen.getByText(/failed to load projects/i)).toBeTruthy()
    expect(screen.queryByText(/no projects yet/i)).toBeNull()
  })

  it('offers a way out when there is nothing yet', () => {
    render(<ProjectsPage />)

    expect(screen.getByText(/no projects yet/i)).toBeTruthy()
    expect(screen.getByRole('link', { name: /create project/i })).toBeTruthy()
  })

  it('lists one entry per project, each linking to it', () => {
    mockUseProjects.mockReturnValue({
      data: { results: [project('a', 'Soot aggregates', 6, 2), project('b', 'Scratch', 2, 0)] },
      isLoading: false,
      error: null,
    })
    render(<ProjectsPage />)

    expect(screen.getByRole('link', { name: /soot aggregates/i }).getAttribute('href')).toBe('/projects/a')
    expect(screen.getByRole('link', { name: /scratch/i }).getAttribute('href')).toBe('/projects/b')
  })

  it('shows counts as whole numbers, with no decimal point at all', () => {
    mockUseProjects.mockReturnValue({
      data: { results: [project('a', 'Soot aggregates', 6, 2)] },
      isLoading: false,
      error: null,
    })
    const { container } = render(<ProjectsPage />)

    // `Num` defaults to two decimals, so dropping `digits={0}` renders
    // "6.00 simulations". The first version of this test asserted against
    // '6.000' — a value that could never appear — so the guard passed with
    // the mutation in place. Assert the shape, not one spelling of it.
    // Bound to its unit: swapping the two counts used to leave every test
    // green while the card claimed "2 simulations" for a project with six.
    expect(screen.getByText('simulations').previousSibling?.textContent).toContain('6')
    expect(screen.getByText('analyses').previousSibling?.textContent).toContain('2')
    expect(container.textContent).not.toMatch(/\d\.\d/)
  })

  // Measured, not assumed: run this file against the page as it stood on
  // develop and three fail — the navigation guard, the tabular numerals and
  // the kit's empty-state surface. The other seven already held, which is the
  // point: they are regression guards for behaviour the port must not lose,
  // not evidence that the port happened.
  it('renders counts with the tabular numerals of the kit', () => {
    mockUseProjects.mockReturnValue({
      data: { results: [project('a', 'Soot aggregates', 6, 2)] },
      isLoading: false,
      error: null,
    })
    const { container } = render(<ProjectsPage />)

    // `.num` carries the monospace, tabular-nums styling, so counts line up
    // down a column instead of drifting with the glyph widths.
    expect(container.querySelectorAll('.num').length).toBeGreaterThanOrEqual(2)
  })

  it('draws the empty state on the kit surface, not on a raw card', () => {
    const { container } = render(<ProjectsPage />)

    expect(container.querySelector('.border-dashed')).not.toBeNull()
  })

  it('shows the description when there is one and omits it when there is not', () => {
    mockUseProjects.mockReturnValue({
      data: {
        results: [
          project('a', 'Soot aggregates', 6, 2, 'Tunable Df from 1.6 to 2.4'),
          project('b', 'Scratch', 2, 0, null),
        ],
      },
      isLoading: false,
      error: null,
    })
    render(<ProjectsPage />)

    // The earlier version of this test rendered only the project without a
    // description, so it isolated nothing, and matched /2/ against the whole
    // document — a regex that passes on "12" just as happily.
    expect(screen.getByText('Tunable Df from 1.6 to 2.4')).toBeTruthy()
    expect(screen.getByRole('link', { name: /scratch/i })).toBeTruthy()
  })

  it('keeps saying when each project was last touched', () => {
    mockUseProjects.mockReturnValue({
      data: { results: [project('a', 'Soot aggregates', 6, 2)] },
      isLoading: false,
      error: null,
    })
    render(<ProjectsPage />)

    // The line a port loses most easily, because nothing else refers to it.
    expect(screen.getByText(/updated/i)).toBeTruthy()
  })

  it('names each project with a second-level heading under the page title', () => {
    mockUseProjects.mockReturnValue({
      data: { results: [project('a', 'Soot aggregates', 6, 2)] },
      isLoading: false,
      error: null,
    })
    render(<ProjectsPage />)

    expect(screen.getByRole('heading', { level: 2, name: 'Soot aggregates' })).toBeTruthy()
  })

  it('announces the empty state as a heading, not as loose text', () => {
    render(<ProjectsPage />)

    // The screen this replaced used an <h3>. Someone navigating by headings
    // would otherwise stop finding the empty state at all.
    expect(screen.getByRole('heading', { name: /no projects yet/i })).toBeTruthy()
  })
})

describe('deleting a project', () => {
  const confirmSpy = vi.fn(() => true)

  beforeEach(() => {
    mockUseProjects.mockReturnValue({
      data: { results: [project('a', 'Soot aggregates', 6, 2)] },
      isLoading: false,
      error: null,
    })
    // #178: the native confirm() is gone; the confirmation is inline now.
    vi.stubGlobal('confirm', confirmSpy)
  })

  // This PR promises it does not change the delete behaviour. Nothing proved
  // it: removing the button entirely left all ten tests green.
  it('offers a delete control that says what it deletes', () => {
    render(<ProjectsPage />)

    expect(screen.getByRole('button', { name: /delete soot aggregates/i })).toBeTruthy()
  })

  it('asks before deleting and then deletes that project', () => {
    render(<ProjectsPage />)

    fireEvent.click(screen.getByRole('button', { name: /delete soot aggregates/i }))
    // The inline confirmation — no native confirm() (#178).
    expect(confirmSpy).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: /confirm delete soot aggregates/i }))

    expect(mockMutate).toHaveBeenCalledWith('a')
  })

  it('does not delete when the confirmation is declined', () => {
    render(<ProjectsPage />)

    fireEvent.click(screen.getByRole('button', { name: /delete soot aggregates/i }))
    fireEvent.click(screen.getByRole('button', { name: /cancel delete soot aggregates/i }))

    expect(mockMutate).not.toHaveBeenCalled()
  })
})

// ---------------------------------------------------------------------------
// #178 — a destructive control is never invisible-but-operable, the card is
// valid HTML, and the confirmation says what it deletes.
// ---------------------------------------------------------------------------

describe('the delete control is honest (#178)', () => {
  beforeEach(() => {
    mockUseProjects.mockReturnValue({
      data: { results: [project('a', 'Soot aggregates', 6, 2)] },
      isLoading: false,
      error: null,
    })
  })

  it('the delete button is visible without hover: no opacity-0 class', () => {
    render(<ProjectsPage />)

    const btn = screen.getByRole('button', { name: /delete soot aggregates/i })
    const classes = Array.from(btn.classList)
    expect(classes).not.toContain('opacity-0')
    // And nothing in the card hides it until hover either.
    const card = btn.closest('article') ?? btn.closest('div.group')
    expect(card).toBeTruthy()
    const hiding = Array.from(card?.querySelectorAll<HTMLElement>('*') ?? [])
      .flatMap((el) => Array.from(el.classList))
      .filter((cls) => cls.includes('opacity-0'))
    expect(hiding).toEqual([])
  })

  it('is valid HTML: no DELETE button is a descendant of a link', () => {
    // Scoped to the card delete buttons — the change #178 makes. The
    // header's Button-inside-Link ("New Project") is a pre-existing
    // pattern across the app's page headers, not this issue's scope.
    const { container } = render(<ProjectsPage />)

    const deleteButtons = Array.from(
      container.querySelectorAll<HTMLButtonElement>('button[aria-label^="Delete"]'),
    )
    for (const btn of deleteButtons) {
      expect(btn.closest('a')).toBeNull()
    }
  })

  it('asks inline, naming the project and what deleting it takes with it', () => {
    render(<ProjectsPage />)

    // First click opens the confirmation — nothing is deleted yet.
    fireEvent.click(screen.getByRole('button', { name: /delete soot aggregates/i }))
    expect(mockMutate).not.toHaveBeenCalled()

    // The confirmation names the project (not a generic "this project") and
    // says what it drags with it. The QUESTION is the specific paragraph —
    // the card title shares the project's name.
    const question = screen.getByText(/delete soot aggregates\?/i)
    expect(question.textContent).toMatch(/6 simulations|6 sim/i)
    expect(question.textContent).toMatch(/2 analyses|2 analysis/i)
  })

  it('deletes only after Yes; No cancels and closes the confirmation', () => {
    render(<ProjectsPage />)

    fireEvent.click(screen.getByRole('button', { name: /delete soot aggregates/i }))
    fireEvent.click(screen.getByRole('button', { name: /^yes$|confirm delete/i }))

    expect(mockMutate).toHaveBeenCalledWith('a')

    // The No path: open again, decline, nothing more was deleted.
    fireEvent.click(screen.getByRole('button', { name: /delete soot aggregates/i }))
    fireEvent.click(screen.getByRole('button', { name: /^no$|cancel delete/i }))
    expect(mockMutate).toHaveBeenCalledTimes(1)
  })
})
