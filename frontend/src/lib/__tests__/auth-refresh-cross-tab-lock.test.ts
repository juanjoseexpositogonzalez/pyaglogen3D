/**
 * #160 — one origin-wide refresh at a time.
 *
 * The coalescing #122 added is per-TAB (a module variable): two tabs are two
 * processes that share credentials in localStorage and nothing else. With
 * rotation + blacklisting on, the surviving 1-in-8 expulsion is a cross-tab
 * collision: tab B presents a token tab A rotated away, retries, and A rotates
 * again inside the retry window.
 *
 * The contract: a Web Locks API lock around the WHOLE refresh (request AND
 * the token write — the window the issue names), with a bounded wait so a
 * hung refresh cannot hang every tab of the origin (the #122 lesson), and a
 * fallback that degrades to today's retry behavior where navigator.locks
 * does not exist — never to ending the session.
 *
 * These witnesses pin the mechanism:
 * - with navigator.locks present, the refresh runs INSIDE the lock request
 *   (the lock callback is what talks to the server);
 * - the lock's wait is bounded (an AbortController times the acquisition);
 * - without navigator.locks, the refresh still works exactly as today.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { authApi, REFRESH_TIMEOUT_MS } from '../auth-api'
import { tokenStorage } from '../token-storage'

const refreshCalls = () =>
  (global.fetch as ReturnType<typeof vi.fn>).mock.calls.filter(([url]) =>
    String(url).includes('/auth/token/refresh/'),
  )

/** A recording stand-in for navigator.locks.request. */
type LockRequest = (
  name: string,
  options: { signal?: AbortSignal },
  callback: () => Promise<unknown>,
) => Promise<unknown>

const makeLocks = () => {
  const calls: { name: string; acquired: boolean; signal?: AbortSignal }[] = []
  const request: LockRequest = (name, options, callback) => {
    calls.push({ name, acquired: true, signal: options.signal })
    return callback()
  }
  return { request, calls }
}

describe('refreshToken with an origin-wide lock (#160)', () => {
  beforeEach(() => {
    tokenStorage.clearTokens()
    tokenStorage.setRefreshToken('refresh-1')
    global.fetch = vi.fn()
  })

  afterEach(() => {
    tokenStorage.clearTokens()
    vi.restoreAllMocks()
  })

  it('runs the refresh inside navigator.locks.request when the API exists', async () => {
    const locks = makeLocks()
    vi.stubGlobal('navigator', { locks })
    ;(global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ access: 'access-2', refresh: 'refresh-2' }),
    } as Response)

    const result = await authApi.refreshToken()

    expect(result).toEqual({ access: 'access-2', refresh: 'refresh-2' })
    // The refresh ran through the lock — the lock callback is what fetched.
    expect(locks.calls).toHaveLength(1)
    expect(locks.calls[0]?.name).toMatch(/refresh/i)
    expect(refreshCalls()).toHaveLength(1)
  })

  it('bounds the lock wait with an abort signal', async () => {
    const locks = makeLocks()
    vi.stubGlobal('navigator', { locks })
    ;(global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ access: 'access-2' }),
    } as Response)

    await authApi.refreshToken()

    // The lock acquisition carries an AbortSignal: a hung holder cannot hang
    // every tab of the origin waiting on the lock (#122's bounded-wait lesson).
    const signal = locks.calls[0]?.signal
    expect(signal).toBeInstanceOf(AbortSignal)
  })

  it('without navigator.locks, the refresh works exactly as today', async () => {
    // The fallback contract: degrade to retry-with-wait, never to ending the
    // session. Today's behavior IS the fallback — the retry loop of #122.
    vi.stubGlobal('navigator', {})
    ;(global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ access: 'access-2' }),
    } as Response)

    const result = await authApi.refreshToken()

    expect(result).toEqual({ access: 'access-2' })
    expect(refreshCalls()).toHaveLength(1)
  })

  /*
    Round-1 rows JD-A-001/JD-B-001 (ledger b42f0bb6): the timer used to live
    until the finally, so an attempt that legitimately ran longer than
    REFRESH_TIMEOUT_MS and failed was misclassified as a wait timeout and
    silently re-run OUTSIDE the lock — presenting a possibly-blacklisted
    token, the exact expulsion class this change removes. The timer now
    stops at GRANT: a slow failed attempt is its own error, never a
    re-run.
  */
  it('a long in-lock attempt that fails is NOT re-run outside the lock', async () => {
    vi.useFakeTimers()
    const locks = makeLocks()
    vi.stubGlobal('navigator', { locks })
    // The fetch inside the lock fails — slowly (beyond REFRESH_TIMEOUT_MS).
    ;(global.fetch as ReturnType<typeof vi.fn>).mockImplementation(
      async () => {
        await new Promise((r) => setTimeout(r, REFRESH_TIMEOUT_MS + 1000))
        return { ok: false, status: 503 } as Response
      },
    )

    const attempt = authApi.refreshToken()
    // Advance past the attempt's own duration and let it settle.
    const settled = attempt.catch(() => 'failed')
    await vi.advanceTimersByTimeAsync(REFRESH_TIMEOUT_MS + 2000)

    // The failure propagated as the 503 it is — not re-run, not swallowed.
    await expect(settled).resolves.toBe('failed')
    // EXACTLY one refresh call: no second outside-the-lock attempt.
    expect(refreshCalls()).toHaveLength(1)

    vi.useRealTimers()
  })

  /*
    Round-1 rows JD-A-002/JD-B-002: the abort-to-fallback branch — the exact
    path the contract singles out ("the fallback must never end the session")
    — had zero coverage. A wait that never grants aborts at the bound and the
    refresh proceeds WITHOUT the lock.
  */
  it('a wait that never grants aborts to the unlocked fallback — no session end', async () => {
    vi.useFakeTimers()
    // A lock that never grants: the request hangs until the signal aborts,
    // then rejects with the AbortError the Web Locks API specifies.
    const locks = {
      request: vi.fn(
        (
          _name: string,
          options: { signal?: AbortSignal },
          _callback: () => Promise<unknown>,
        ) =>
          new Promise((_resolve, reject) => {
            options.signal?.addEventListener('abort', () => {
              reject(new DOMException('The lock request was aborted.', 'AbortError'))
            })
          }),
      ),
    }
    vi.stubGlobal('navigator', { locks })
    // The fallback fetch succeeds.
    ;(global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ access: 'access-fallback' }),
    } as Response)

    const attempt = authApi.refreshToken()
    // Past the acquisition bound: the wait aborts, the fallback runs.
    await vi.advanceTimersByTimeAsync(REFRESH_TIMEOUT_MS + 100)

    const result = await attempt

    // The refresh completed — through the unlocked fallback.
    expect(result).toEqual({ access: 'access-fallback' })
    expect(refreshCalls()).toHaveLength(1)
    // And the session never ended: the token is still in storage.
    expect(tokenStorage.getRefreshToken()).toBe('refresh-1')

    vi.useRealTimers()
  })

  /*
    Round-1 row JD-B-003: the in-lock fetch carries its own bound, so a
    stalled request cannot hold the origin-wide lock for minutes while
    every other tab falls back.
  */
  it('the in-lock fetch carries a bounded signal', async () => {
    const locks = makeLocks()
    vi.stubGlobal('navigator', { locks })
    ;(global.fetch as ReturnType<typeof vi.fn>).mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ access: 'access-2' }),
    } as Response)

    await authApi.refreshToken()

    const [, init] = (global.fetch as ReturnType<typeof vi.fn>).mock.calls.find(
      ([url]) => String(url).includes('/auth/token/refresh/'),
    ) as [string, RequestInit]
    expect(init.signal).toBeDefined()
  })
})
