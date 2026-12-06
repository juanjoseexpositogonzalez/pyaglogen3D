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

import { authApi } from '../auth-api'
import { tokenStorage } from '../token-storage'

/** Resolves only when the test says so. */
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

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
})
