/**
 * #162 — a failed session restore is not a sign-out: the dashboard's route
 * guard must not redirect when the mount-time fetch failed with a 5xx or a
 * dropped connection — the user's session is intact (a stored refresh token
 * the guards cannot see), and expelling them onto the sign-in screen for a
 * server hiccup is the issue's defect.
 *
 * These witnesses pin the guard's three outcomes: a genuine sign-out still
 * redirects; a failed restore stays on the page with a retry; the loading
 * state is unchanged.
 */

import { render, screen, fireEvent } from '@testing-library/react'
import React from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { mockUseProjects, mockUseAuth, mockPush, mockRefreshUser } = vi.hoisted(() => ({
  mockUseProjects: vi.fn(),
  mockUseAuth: vi.fn(),
  mockPush: vi.fn(),
  mockRefreshUser: vi.fn(),
}))

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: mockPush, replace: vi.fn() }),
  usePathname: () => '/dashboard',
}))

vi.mock('next/link', () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) =>
    React.createElement('a', { href }, children),
}))

vi.mock('@/hooks/useProjects', () => ({
  useProjects: () => mockUseProjects(),
}))

vi.mock('@/contexts/AuthContext', () => ({
  useAuth: () => ({ ...mockUseAuth(), refreshUser: mockRefreshUser }),
}))

import DashboardPage from '../page'

beforeEach(() => {
  vi.clearAllMocks()
  mockPush.mockClear()
  mockRefreshUser.mockClear()
  mockUseProjects.mockReturnValue({ data: { results: [] }, isLoading: false, error: null })
})

// The guard's own flags, in the shape the context exposes.
const auth = (overrides: Record<string, unknown> = {}) => ({
  user: null,
  isLoading: false,
  isRestoring: false,
  storageBlocked: false,
  sessionFailed: false,
  isAuthenticated: false,
  ...overrides,
})

describe('the dashboard guard does not expel on a failed restore (#162)', () => {
  it('a genuinely signed-out visitor is still redirected to login', () => {
    mockUseAuth.mockReturnValue(auth())
    render(<DashboardPage />)

    expect(mockPush).toHaveBeenCalledWith('/auth/login')
  })

  it('a failed restore (5xx, credentials intact) stays on the page — no redirect', () => {
    mockUseAuth.mockReturnValue(auth({ sessionFailed: true }))
    render(<DashboardPage />)

    expect(mockPush).not.toHaveBeenCalledWith('/auth/login')
  })

  it('a failed restore shows the failure and offers a retry', () => {
    mockUseAuth.mockReturnValue(auth({ sessionFailed: true }))
    render(<DashboardPage />)

    const alert = screen.getByRole('alert')
    expect(alert.textContent).toMatch(/could not be reached|answered with an error/i)
    const retry = screen.getByRole('button', { name: /try again|retry/i })
    fireEvent.click(retry)
    expect(mockRefreshUser).toHaveBeenCalledTimes(1)
  })

  it('a signed-in user sees the dashboard as before (no regression)', () => {
    mockUseAuth.mockReturnValue(
      auth({
        user: { id: 'u1', email: 'a@b.c', is_staff: false },
        isAuthenticated: true,
      }),
    )
    render(<DashboardPage />)

    expect(mockPush).not.toHaveBeenCalled()
    expect(screen.getByRole('heading', { level: 1 })).toBeTruthy()
  })
})
