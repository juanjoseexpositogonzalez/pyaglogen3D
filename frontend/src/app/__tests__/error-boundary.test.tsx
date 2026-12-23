/**
 * The app-level error boundaries.
 *
 * Why these exist: until now the app had NO error boundary anywhere — no
 * `error.tsx`, no `global-error.tsx`, no `componentDidCatch`. A render crash
 * therefore unmounted the tree and left the user with a frozen or blank
 * screen carrying no message, no reason and no way out. That silence cost a
 * full diagnosis cycle: a blank batch page was blamed on a stale cache and
 * came back after a clean deploy, because the real error was never shown to
 * anyone — not to the user, not to us.
 *
 * What is pinned here is the contract of that failure: the screen says
 * something failed, offers the way back (retry / go home), and surfaces the
 * identifier a report can be built on (Next's `digest` for the server-side
 * crash). The visual shell is the kit's; the guarantees are these.
 */
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import ErrorBoundary from '../error'
import GlobalErrorBoundary from '../global-error'

describe('app error boundary (error.tsx)', () => {
  it('announces the failure instead of rendering nothing', () => {
    render(<ErrorBoundary error={new Error('boom')} reset={() => {}} />)

    // An alert, so a screen reader is told without having to go looking.
    const alert = screen.getByRole('alert')
    expect(alert).toBeTruthy()
    expect(alert.textContent).toMatch(/something went wrong/i)
  })

  it('shows the error message so the reader knows what failed', () => {
    render(<ErrorBoundary error={new Error('Failed to load batch')} reset={() => {}} />)
    expect(screen.getByText(/Failed to load batch/)).toBeTruthy()
  })

  it('offers a retry that calls reset', () => {
    const reset = vi.fn()
    render(<ErrorBoundary error={new Error('boom')} reset={reset} />)

    fireEvent.click(screen.getByRole('button', { name: /try again/i }))
    expect(reset).toHaveBeenCalledTimes(1)
  })

  it('offers a way out that does not depend on the broken route', () => {
    render(<ErrorBoundary error={new Error('boom')} reset={() => {}} />)
    const home = screen.getByRole('link', { name: /dashboard/i })
    expect(home.getAttribute('href')).toBe('/dashboard')
  })

  it('surfaces the digest of a server-side crash, which is all the user can report', () => {
    const error = Object.assign(new Error('boom'), { digest: 'abc123' })
    render(<ErrorBoundary error={error} reset={() => {}} />)
    expect(screen.getByText(/abc123/)).toBeTruthy()
  })

  it('still says something when the error carries no message', () => {
    render(<ErrorBoundary error={new Error('')} reset={() => {}} />)
    const alert = screen.getByRole('alert')
    expect(alert.textContent).toMatch(/something went wrong/i)
    // No empty hole where the reason should be.
    expect(screen.getByText(/no further detail/i)).toBeTruthy()
  })
})

describe('global error boundary (global-error.tsx)', () => {
  /*
    `global-error.tsx` replaces the root layout, so it must render its own
    <html>/<body>. Testing Library mounts into a div: React warns about the
    nesting but renders, which is enough to pin the contract that matters —
    the message and the way out exist even when the layout itself crashed.
  */
  it('announces the failure and offers a retry', () => {
    const reset = vi.fn()
    render(<GlobalErrorBoundary error={new Error('layout exploded')} reset={reset} />)

    expect(screen.getByRole('alert').textContent).toMatch(/something went wrong/i)
    fireEvent.click(screen.getByRole('button', { name: /try again/i }))
    expect(reset).toHaveBeenCalledTimes(1)
  })
})
