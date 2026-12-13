/**
 * #426 — a sign-out the server could not complete must be said out loud.
 *
 * The #424 wave gave LogoutView an honest failure answer: on an
 * infrastructure failure inside token.blacklist() it answers 503
 * {"revoked": false} — the client (whose credentials were about to be
 * wiped) must know the revocation did not happen. But no client code read
 * it: `authApi.logout()` fired the request and dropped the answer, and
 * `AuthContext.logout()` wiped and routed regardless. The user saw a
 * completed sign-out while the refresh token stayed live for up to seven
 * days. Found by the release review of PR #425 (convergent JD-A-001/JD-B-001
 * of frozen ledger 3d93360a).
 *
 * The owner's decision (Option B: wipe local + inform): the local wipe and
 * the route to /auth/login happen in ALL cases — a reader whose revocation
 * failed is never trapped. What changes is honesty: a revocation the server
 * did not confirm lands on the sign-in screen with a persistent notice,
 * delivered the same way the OAuth `?error=` already lands (a query param
 * the login page reads once on mount).
 *
 * These witnesses run the REAL `authApi.logout()` — only the mount-time
 * restore is mocked away — so the retry window, the outcome shape and the
 * landing URL are all exercised end to end through fetch.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import React from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { mockRefreshToken, mockGetMe, mockPush, mockReplace } = vi.hoisted(() => ({
  mockRefreshToken: vi.fn(),
  mockGetMe: vi.fn(),
  mockPush: vi.fn(),
  mockReplace: vi.fn(),
}))

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: mockPush, replace: mockReplace }),
  usePathname: () => '/dashboard',
}))

vi.mock('next/link', () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) =>
    React.createElement('a', { href }, children),
}))

vi.mock('@/lib/auth-api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/auth-api')>()
  return {
    ...actual,
    authApi: {
      ...actual.authApi,
      // Only the mount-time restore is staged; `logout` stays the REAL one —
      // the retry window and the outcome shape are the units under test.
      refreshToken: (...args: unknown[]) => mockRefreshToken(...args),
      getMe: (...args: unknown[]) => mockGetMe(...args),
    },
  }
})

import { AuthProvider, useAuth } from '@/contexts/AuthContext'
import LoginPage from '@/app/auth/login/page'

/** ADR-shaped local response stub, like the sibling lib suites use. */
function jsonResponse(status: number, body: unknown = {}): Response {
  return { ok: status >= 200 && status < 300, status, json: async () => body } as Response
}

const fetchMock = () => global.fetch as ReturnType<typeof vi.fn>
const logoutCalls = () =>
  fetchMock().mock.calls.filter(([url]) => String(url).includes('/auth/logout/'))

/**
 * Drives the context's `logout` and narrates the state a reader perceives.
 */
function Probe() {
  const { user, isLoading, logout } = useAuth()
  return (
    <div>
      <p data-testid="state">
        {`loading=${String(isLoading)} user=${user?.email ?? 'none'}`}
      </p>
      <button onClick={() => void logout()}>sign out</button>
    </div>
  )
}

const state = () => screen.getByTestId('state').textContent

/** Signed in as ana, with a stored refresh token the real logout will send. */
async function renderSignedIn() {
  localStorage.setItem('pyaglogen3d_refresh_token', 'refresh-1')
  mockRefreshToken.mockResolvedValue({ access: 'a' })
  mockGetMe.mockResolvedValue({ id: 'u1', email: 'ana@example.org' })
  render(
    <AuthProvider>
      <Probe />
    </AuthProvider>,
  )
  await waitFor(() => expect(state()).toBe('loading=false user=ana@example.org'))
}

beforeEach(() => {
  localStorage.clear()
  vi.clearAllMocks()
  global.fetch = vi.fn()
})

afterEach(() => {
  vi.clearAllMocks()
  vi.restoreAllMocks()
  // #419: the URL is file-global state that outlives any test that writes a
  // query param — restoring it here keeps one red test from cascading into
  // the next test's initial DOM.
  window.history.replaceState({}, '', '/auth/login')
})

describe('#426 — the sign-out the server could not complete', () => {
  it('wipes local, routes to login, and the notice is on the landing screen', { timeout: 15_000 }, async () => {
    await renderSignedIn()
    // The 503 that PERSISTS: every attempt of the retry window fails with
    // the honest answer #424 gave the view.
    fetchMock().mockImplementation(async (url: unknown) =>
      String(url).includes('/auth/logout/')
        ? jsonResponse(503, { revoked: false, detail: 'Revocation failed' })
        : jsonResponse(200),
    )

    fireEvent.click(screen.getByText('sign out'))

    // Option B: the wipe happens in ALL cases — user gone, credential gone.
    await waitFor(
      () => expect(state()).toBe('loading=false user=none'),
      { timeout: 12_000 },
    )
    expect(localStorage.getItem('pyaglogen3d_refresh_token')).toBeNull()
    // The bounded retry window ran its course before honesty was served.
    expect(logoutCalls()).toHaveLength(3)
    // And the route carries the fact: the same one-shot query-param read
    // the OAuth ?error= uses.
    expect(mockReplace).toHaveBeenCalledWith('/auth/login?logout=revocation-failed')

    // The screen that URL mounts: the notice, with both of its facts —
    // the sign-out did not complete on the server, and the session may
    // remain active there (up to 7 days).
    window.history.replaceState({}, '', '/auth/login?logout=revocation-failed')
    render(
      <AuthProvider>
        <LoginPage />
      </AuthProvider>,
    )
    const notice = screen.getByRole('note')
    expect(notice.textContent).toMatch(/did not finish on the server/i)
    expect(notice.textContent).toMatch(/up to 7 days/i)
  })

  it('a transient 503 that a retry rescues completes with no notice (#426 round 2, JD-A-005)', { timeout: 15_000 }, async () => {
    await renderSignedIn()
    // The branch the retry window exists for: a DB blip on the first
    // attempt, health on the second. Nothing would go red if the loop
    // stopped retrying the 503 while still retrying the 429 — this pins it.
    fetchMock().mockImplementation(async (url: unknown, init?: RequestInit) => {
      if (!String(url).includes('/auth/logout/')) return jsonResponse(200)
      const called = logoutCalls().length
      void init
      return called <= 1
        ? jsonResponse(503, { revoked: false, detail: 'Revocation failed' })
        : jsonResponse(200, { revoked: true })
    })

    fireEvent.click(screen.getByText('sign out'))

    await waitFor(
      () => expect(state()).toBe('loading=false user=none'),
      { timeout: 12_000 },
    )
    expect(logoutCalls()).toHaveLength(2)
    expect(mockPush).toHaveBeenCalledWith('/auth/login')
    expect(mockReplace).not.toHaveBeenCalledWith('/auth/login?logout=revocation-failed')
  })

  it('a 429 that outlives the retry window surfaces the notice (#426 round 2, JD-B-005)', { timeout: 15_000 }, async () => {
    await renderSignedIn()
    // The contract lists a 429 that PERSISTS as a revoked:false case and the
    // terminal check treats it distinctly — this pins that branch: without
    // it a persistent throttle routes to the clean success URL.
    fetchMock().mockImplementation(async (url: unknown) =>
      String(url).includes('/auth/logout/')
        ? jsonResponse(429, { detail: 'Request was throttled.' })
        : jsonResponse(200),
    )

    fireEvent.click(screen.getByText('sign out'))

    await waitFor(
      () => expect(state()).toBe('loading=false user=none'),
      { timeout: 12_000 },
    )
    expect(logoutCalls()).toHaveLength(3)
    expect(mockReplace).toHaveBeenCalledWith('/auth/login?logout=revocation-failed')
  })

  it('a rejection inside logout still lands on the sign-in screen (#426 round 2, JD-A-003/JD-B-002)', { timeout: 15_000 }, async () => {
    await renderSignedIn()
    // The storage-blocked read (#302) makes authApi.logout() itself reject.
    // Option B's never-a-trap promise: the wipe and the route still happen.
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('StorageBlockedError')
    })

    fireEvent.click(screen.getByText('sign out'))

    await waitFor(
      () => expect(state()).toBe('loading=false user=none'),
      { timeout: 12_000 },
    )
    /*
      #426 round 3 (JD-B2-002): the tightened claim. A rejected logout also
      never confirmed the revocation, so the landing carries the notice
      param — asserted SPECIFICALLY, not via an includes() that a clean
      /auth/login would satisfy. The credential wipe is NOT asserted here
      and that is honest: the throw fires in authApi.logout's first
      statement, BEFORE its own clearTokens runs — a browser whose
      localStorage read throws (the #302 class) could never have stored
      the token, so there is nothing wipeable on this path; the context's
      finally wipes the user state and routes, which is the never-a-trap
      promise's reachable part.
    */
    await waitFor(() =>
      expect(mockReplace).toHaveBeenCalledWith('/auth/login?logout=revocation-failed'),
    )
  })

  it('a throttled first attempt that a retry rescues completes with no notice', { timeout: 15_000 }, async () => {
    await renderSignedIn()
    // 429 is transient: the first attempt is throttled, the retry goes
    // through. The reader must not be alarmed over a blip that recovered.
    const answers = [jsonResponse(429), jsonResponse(200, { revoked: true })]
    fetchMock().mockImplementation(async (url: unknown) => {
      if (String(url).includes('/auth/logout/')) {
        return answers.shift() ?? jsonResponse(200)
      }
      return jsonResponse(200)
    })

    fireEvent.click(screen.getByText('sign out'))

    await waitFor(
      () => expect(state()).toBe('loading=false user=none'),
      { timeout: 12_000 },
    )
    // The retry actually happened: two attempts, not one.
    expect(logoutCalls()).toHaveLength(2)
    expect(mockPush).toHaveBeenCalledWith('/auth/login')
    expect(mockPush).not.toHaveBeenCalledWith('/auth/login?logout=revocation-failed')

    // The landing screen at that URL is a clean form: no notice.
    window.history.replaceState({}, '', '/auth/login')
    render(
      <AuthProvider>
        <LoginPage />
      </AuthProvider>,
    )
    expect(screen.queryByRole('note')).toBeNull()
  })

  it('a successful logout shows no notice (regression guard: the notice is ONLY for revocation-failed)', { timeout: 15_000 }, async () => {
    await renderSignedIn()
    fetchMock().mockImplementation(async (url: unknown) =>
      String(url).includes('/auth/logout/')
        ? jsonResponse(200, { revoked: true })
        : jsonResponse(200),
    )

    fireEvent.click(screen.getByText('sign out'))

    await waitFor(
      () => expect(state()).toBe('loading=false user=none'),
      { timeout: 12_000 },
    )
    expect(logoutCalls()).toHaveLength(1)
    expect(mockPush).toHaveBeenCalledWith('/auth/login')
    expect(mockPush).not.toHaveBeenCalledWith('/auth/login?logout=revocation-failed')
  })

  it('a request that never got an answer is the same honesty: notice, never a trap', { timeout: 15_000 }, async () => {
    await renderSignedIn()
    // A dropped request revoked nothing either — the token may stay live
    // for its full seven-day lifetime. Under the owner's honesty decision
    // ("when the server could not revoke, the user is told") an unanswered
    // sign-out gets the same persistent notice, never a completed-sign-out
    // fiction. The wipe still happens: the reader is never trapped.
    fetchMock().mockRejectedValue(new TypeError('offline'))

    fireEvent.click(screen.getByText('sign out'))

    await waitFor(
      () => expect(state()).toBe('loading=false user=none'),
      { timeout: 12_000 },
    )
    expect(localStorage.getItem('pyaglogen3d_refresh_token')).toBeNull()
    expect(mockReplace).toHaveBeenCalledWith('/auth/login?logout=revocation-failed')
  })

  it('a 200 that says revoked:false (nothing left to revoke) is a success, not a failure', { timeout: 15_000 }, async () => {
    await renderSignedIn()
    // The endpoint's idempotent answer for an invalid, expired or
    // already-blacklisted token: 200 with revoked:false — the logout's own
    // postcondition (this session does not work) already holds. Reading the
    // body's field naively would alarm every double logout.
    fetchMock().mockImplementation(async (url: unknown) =>
      String(url).includes('/auth/logout/')
        ? jsonResponse(200, { revoked: false })
        : jsonResponse(200),
    )

    fireEvent.click(screen.getByText('sign out'))

    await waitFor(
      () => expect(state()).toBe('loading=false user=none'),
      { timeout: 12_000 },
    )
    expect(mockPush).toHaveBeenCalledWith('/auth/login')
    expect(mockPush).not.toHaveBeenCalledWith('/auth/login?logout=revocation-failed')
  })
})
