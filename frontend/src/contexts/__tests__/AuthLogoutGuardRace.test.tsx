/**
 * #426 round 3 (JD-A2-001/JD-A2-002): the integration witness for the
 * guard-supersede race. The round-2 isSigningOut flag was inert — cleared in
 * the same batched block as the wipe, so no render ever had user null with
 * the flag true, and the guards' clean push superseded the param navigation
 * (reproduced by the judge with this repo's own React 18.3.1). The unit
 * witnesses could not see it: both sides of the coupling were mocked.
 *
 * This witness mounts the REAL DashboardPage (a real guard) inside the REAL
 * AuthProvider, drives a 503 sign-out, and pins the NAVIGATION SEQUENCE: the
 * param route is the LAST navigation issued — no guard push may follow it.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import React from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { mockPush, mockReplace, mockUsePathname } = vi.hoisted(() => ({
  mockPush: vi.fn(),
  mockReplace: vi.fn(),
  mockUsePathname: vi.fn(),
}))

vi.mock('next/navigation', () => ({
  useRouter: () => ({
    push: mockPush,
    replace: mockReplace,
    prefetch: vi.fn(),
  }),
  usePathname: () => mockUsePathname(),
  useSearchParams: () => ({ get: () => null }),
}))

vi.mock('next/link', () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) =>
    React.createElement('a', { href }, children),
}))

vi.mock('@/lib/auth-api', () => ({
  authApi: {
    // The restore: signed in, so the dashboard mounts its content.
    refreshToken: vi.fn().mockResolvedValue({}),
    getMe: vi.fn().mockResolvedValue({ id: 'u1', email: 'ada@example.org' }),
    logout: vi.fn().mockResolvedValue({ revoked: false }),
  },
}))

vi.mock('@/lib/api', () => ({
  projectsApi: { list: vi.fn().mockResolvedValue({ results: [], count: 0 }) },
}))

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import { AuthProvider } from '../AuthContext'
import AppShell from '../../components/shell/AppShell'
import DashboardPage from '../../app/dashboard/page'

const signOutButton = () => screen.findByRole('button', { name: /sign out/i })

describe('#426: the guard must not supersede the sign-out landing', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    mockUsePathname.mockReturnValue('/dashboard')
    localStorage.setItem('pyaglogen3d_refresh_token', 'refresh-token-1')
  })

  it('the param navigation is the LAST one issued — no guard push follows it', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const { rerender } = render(
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <AppShell>
            <DashboardPage />
          </AppShell>
        </AuthProvider>
      </QueryClientProvider>,
    )
    const rerenderWithNewPathname = () => {
      rerender(
        <QueryClientProvider client={queryClient}>
          <AuthProvider>
            <AppShell>
              <DashboardPage />
            </AppShell>
          </AuthProvider>
        </QueryClientProvider>,
      )
    }

    // The dashboard content mounts (the restore succeeded).
    await waitFor(() =>
      expect(screen.getByRole('heading', { level: 1 })).toBeTruthy(),
    )
    fireEvent.click(await signOutButton())

    // The logout's revocation failed (revoked: false): the landing carries
    // the param. The guard (user just went null) must stay quiet.
    await waitFor(() =>
      expect(mockReplace).toHaveBeenCalledWith('/auth/login?logout=revocation-failed'),
    )

    // Give any late guard effect a chance to run, then pin the SEQUENCE:
    // no clean /auth/login push may follow the param navigation.
    await new Promise((r) => setTimeout(r, 50))
    const guardPushAfter = mockPush.mock.calls.some(
      (c) => String(c[0]) === '/auth/login',
    )
    expect(guardPushAfter).toBe(false)

    /*
      #426 round 4 (JD-A3-001): the flag must not STRAND. The round-3 shape
      (cleared only on session-return) left it true forever for a visitor
      who signed out and did not sign back in — every guarded page spun a
      permanent "Redirecting..." with no TopBar to escape through. The
      flag now clears on the /auth/ landing (the pathname effect): after
      the navigation settles, a genuinely sessionless visitor's guard must
      fire again. Simulate the landing (the pathname changes to the
      sign-in route) and the guard re-arms.
    */
    await act(async () => {
      mockUsePathname.mockReturnValue('/auth/login')
      rerenderWithNewPathname()
    })
    await new Promise((r) => setTimeout(r, 50))
    expect(mockPush).toHaveBeenCalledWith('/auth/login')
  })
})
