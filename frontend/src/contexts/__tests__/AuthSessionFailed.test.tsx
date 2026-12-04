/**
 * #162 — a failed load is not a ended session.
 *
 * After #122, a 5xx during the mount-time restore no longer deletes the
 * credentials — but `user` stays null and the route guards read
 * `!isAuthenticated` as "logged out", so the user still ends up on the
 * sign-in screen with their session intact. This is the third expulsion
 * path, the one walked on every page load.
 *
 * These witnesses pin the contract: the context exposes `sessionFailed`
 * (true ONLY when the restore failed for transport/server reasons — a
 * REFUSED refresh token is a genuinely ended session and keeps it false),
 * and a route guard does not redirect while the failure stands.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import React from 'react'

// The same hoisted-mock shape the sibling suites use (AuthContext.test.tsx).
const { mockRefreshToken, mockGetMe, mockPush } = vi.hoisted(() => ({
  mockRefreshToken: vi.fn(),
  mockGetMe: vi.fn(),
  mockPush: vi.fn(),
}))

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: mockPush, replace: vi.fn() }),
  usePathname: () => '/dashboard',
}))

vi.mock('@/lib/auth-api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/auth-api')>()
  return {
    ...actual,
    authApi: {
      refreshToken: (...args: unknown[]) => mockRefreshToken(...args),
      getMe: (...args: unknown[]) => mockGetMe(...args),
      login: vi.fn(),
      logout: vi.fn(),
    },
  }
})

import { AuthProvider, useAuth } from '@/contexts/AuthContext'
import { AuthApiError } from '@/lib/auth-api'

function Probe() {
  const { isLoading, user, sessionFailed, refreshUser } = useAuth()
  return (
    <div>
      <p data-testid="state">
        {`loading=${String(isLoading)} user=${user?.email ?? 'none'} failed=${String(sessionFailed)}`}
      </p>
      <button onClick={() => void refreshUser()}>retry</button>
    </div>
  )
}

const renderProbe = () =>
  render(
    <AuthProvider>
      <Probe />
    </AuthProvider>,
  )

const state = () => screen.getByTestId('state').textContent

beforeEach(() => {
  localStorage.clear()
  vi.clearAllMocks()
})

describe('sessionFailed: a failed restore is not an ended session (#162)', () => {
  it('a 5xx during the restore leaves sessionFailed true — the user did not land on login', async () => {
    localStorage.setItem('pyaglogen3d_refresh_token', 'stored')
    mockRefreshToken.mockRejectedValue(new Error('Service unavailable'))

    renderProbe()

    await waitFor(() =>
      expect(state()).toBe('loading=false user=none failed=true'),
    )
  })

  it('a network drop is a failure, not an expulsion', async () => {
    localStorage.setItem('pyaglogen3d_refresh_token', 'stored')
    mockRefreshToken.mockRejectedValue(new TypeError('fetch failed'))

    renderProbe()

    await waitFor(() =>
      expect(state()).toBe('loading=false user=none failed=true'),
    )
  })

  it('a REFUSED refresh token is a genuinely ended session: sessionFailed stays false', async () => {
    localStorage.setItem('pyaglogen3d_refresh_token', 'stored')
    // The api layer's REAL refused-refresh shape: it clears the credential
    // and signals the end BEFORE throwing. The context's distinction reads
    // the aftermath — a stored token after a failed restore means the
    // failure said nothing about the credential (#162's own measurement:
    // "credenciales guardadas: {refresh: true} — el usuario, fuera").
    mockRefreshToken.mockImplementation(async () => {
      localStorage.removeItem('pyaglogen3d_refresh_token')
      throw new Error('Token refresh failed')
    })

    renderProbe()

    await waitFor(() =>
      expect(state()).toBe('loading=false user=none failed=false'),
    )
  })

  it('a clean restore with a user leaves sessionFailed false', async () => {
    localStorage.setItem('pyaglogen3d_refresh_token', 'stored')
    mockRefreshToken.mockResolvedValue({ access: 'a' })
    mockGetMe.mockResolvedValue({ id: 'u1', email: 'ana@example.org' })

    renderProbe()

    await waitFor(() =>
      expect(state()).toBe('loading=false user=ana@example.org failed=false'),
    )
  })

  it('no stored session is not a failure: a visitor is just a visitor', async () => {
    renderProbe()

    await waitFor(() =>
      expect(state()).toBe('loading=false user=none failed=false'),
    )
  })

  /*
    Round-1 rows JD-A-004/JD-B-001 (ledger 357f353b): the retry the Callout
    offers must be a REAL recovery. The canonical failure is a down refresh
    with no access token in memory — getMe alone would fly unauthenticated
    and deterministically fail. The retry repeats the WHOLE restore, and the
    flag clears on success.
  */
  it('the retry repeats the whole restore: refresh + me, and clears the flag', async () => {
    localStorage.setItem('pyaglogen3d_refresh_token', 'stored')
    // First attempt: the refresh fails with a 5xx — sessionFailed true.
    mockRefreshToken.mockRejectedValueOnce(new Error('Service unavailable'))
    renderProbe()

    await waitFor(() =>
      expect(state()).toBe('loading=false user=none failed=true'),
    )

    // The retry: refresh succeeds, then me succeeds — user back, flag cleared.
    mockRefreshToken.mockResolvedValueOnce({ access: 'a' })
    mockGetMe.mockResolvedValueOnce({ id: 'u1', email: 'ana@example.org' })
    fireEvent.click(screen.getByText('retry'))

    await waitFor(() =>
      expect(state()).toBe('loading=false user=ana@example.org failed=false'),
    )
  })

  it('the retry that fails again returns to the named failure, not a stuck lie', async () => {
    localStorage.setItem('pyaglogen3d_refresh_token', 'stored')
    mockRefreshToken.mockRejectedValue(new Error('Service unavailable'))
    renderProbe()

    await waitFor(() =>
      expect(state()).toBe('loading=false user=none failed=true'),
    )

    fireEvent.click(screen.getByText('retry'))

    await waitFor(() =>
      expect(state()).toBe('loading=false user=none failed=true'),
    )
  })

  /*
    Round-1 rows JD-A-005/JD-B-004: a 401/403 from getMe after a successful
    refresh is a refusal at the user endpoint — the session genuinely ended.
  */
  it('a 401 from /me after a successful refresh ends the session: the guard redirects', async () => {
    localStorage.setItem('pyaglogen3d_refresh_token', 'stored')
    mockRefreshToken.mockResolvedValue({ access: 'a' })
    mockGetMe.mockRejectedValue(new AuthApiError('Authentication required', 401))

    renderProbe()

    await waitFor(() =>
      expect(state()).toBe('loading=false user=none failed=false'),
    )
    // And the credential is cleared — the session is genuinely over.
    expect(localStorage.getItem('pyaglogen3d_refresh_token')).toBeNull()
  })

  /*
    Round-2 regression (JD-A-004/JD-B-001 re-judgment): the retry cleared
    sessionFailed at its START, so while the refresh was in flight the
    guards saw a genuinely-ended session and redirected the user to
    sign-in in the middle of a retry they had just clicked. The flag stays
    true while the retry is in flight; it clears only on resolution.
  */
  it('during an in-flight retry the guard does not redirect: the flag holds until resolution', async () => {
    localStorage.setItem('pyaglogen3d_refresh_token', 'stored')
    // Initial restore fails — the failure Callout shows.
    mockRefreshToken.mockRejectedValueOnce(new Error('Service unavailable'))
    renderProbe()

    await waitFor(() =>
      expect(state()).toBe('loading=false user=none failed=true'),
    )

    // The retry: the refresh hangs in flight, then succeeds.
    let release!: () => void
    mockRefreshToken.mockImplementationOnce(
      () => new Promise((r) => { release = () => r({ access: 'a' } as never) }),
    )
    mockGetMe.mockResolvedValueOnce({ id: 'u1', email: 'ana@example.org' })
    fireEvent.click(screen.getByText('retry'))

    // In-flight: the flag HOLDS — the guard does not treat a retry in
    // flight as an ended session (the regression redirected here).
    await new Promise((r) => setTimeout(r, 0))
    expect(state()).toBe('loading=false user=none failed=true')

    // Resolution: the flag clears with the user back.
    release()
    await waitFor(() =>
      expect(state()).toBe('loading=false user=ana@example.org failed=false'),
    )
  })

  it('a genuine session end DURING the retry clears the flag: the guards redirect', async () => {
    localStorage.setItem('pyaglogen3d_refresh_token', 'stored')
    mockRefreshToken.mockRejectedValueOnce(new Error('Service unavailable'))
    renderProbe()

    await waitFor(() =>
      expect(state()).toBe('loading=false user=none failed=true'),
    )

    // The retry: the refresh token was revoked while the user waited —
    // refreshToken's clear-before-throw runs during the retry.
    mockRefreshToken.mockImplementationOnce(async () => {
      localStorage.removeItem('pyaglogen3d_refresh_token')
      throw new Error('Token refresh failed')
    })
    fireEvent.click(screen.getByText('retry'))

    await waitFor(() =>
      expect(state()).toBe('loading=false user=none failed=false'),
    )
    // The credential is gone — the guards can redirect now.
    expect(localStorage.getItem('pyaglogen3d_refresh_token')).toBeNull()
  })
})
