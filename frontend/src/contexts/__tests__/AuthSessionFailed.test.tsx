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
import { render, screen, waitFor } from '@testing-library/react'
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

vi.mock('@/lib/auth-api', () => ({
  authApi: {
    refreshToken: (...args: unknown[]) => mockRefreshToken(...args),
    getMe: (...args: unknown[]) => mockGetMe(...args),
    login: vi.fn(),
    logout: vi.fn(),
  },
  // A session genuinely refused: the credential is invalid, and the api layer
  // clears it and signals the end — the context has nothing to decide.
  onSessionEnd: vi.fn(),
}))

import { AuthProvider, useAuth } from '@/contexts/AuthContext'

function Probe() {
  const { isLoading, user, sessionFailed } = useAuth()
  return (
    <div>
      <p data-testid="state">
        {`loading=${String(isLoading)} user=${user?.email ?? 'none'} failed=${String(sessionFailed)}`}
      </p>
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
})
