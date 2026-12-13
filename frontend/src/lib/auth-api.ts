/**
 * Authentication API client.
 */

import type {
  AuthResponse,
  AuthError,
  ChangePasswordData,
  LoginCredentials,
  RegisterData,
  UpdateProfileData,
  User,
} from './auth-types'
import { endSession } from './session-end'
import { tokenStorage } from './token-storage'

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1'

/**
 * The refresh in flight, shared by every caller that needs one.
 *
 * The access token lives in memory, so a full page load starts without one and
 * the screen's requests all receive 401 together. Without this slot each of
 * them asks for its own refresh with the same token; the server rotates and
 * blacklists, the first one wins, and the rest are rejected. Measured on the
 * project detail screen: five genuinely overlapping refreshes, and the session
 * destroyed in two loads out of eight.
 */
let refreshInFlight: Promise<{ access: string }> | null = null

/**
 * #160: the Web Locks API's request method, locally typed — jsdom and older
 * browsers do not carry navigator.locks, so the type is ours, and its
 * absence at runtime is the fallback path, not an error.
 */
type LockRequest = (
  name: string,
  options: { signal?: AbortSignal },
  callback: () => Promise<unknown>,
) => Promise<unknown>

/**
 * How long a caller waits for the shared refresh before giving up.
 *
 * Giving up is not cancelling: the request keeps running and the server may
 * well rotate the token. That is deliberate: the answer, if it arrives, is
 * stored, because discarding it would leave the client holding a credential
 * the server has already replaced, and the next attempt would fail for good.
 */
export const REFRESH_TIMEOUT_MS = 10_000

/**
 * Bumped whenever the user signs out, so work started under the old session
 * can recognise that it no longer speaks for anyone.
 *
 * Without it, a refresh answering during sign-out writes the tokens back and
 * restores the auth cookie: the user asked to leave and stayed inside.
 */
let sessionGeneration = 0

/** Rejects after the bound, leaving the underlying request to finish. */
function withTimeout<T>(promise: Promise<T>): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(
      () => reject(new AuthApiError('Token refresh timed out', 408)),
      REFRESH_TIMEOUT_MS,
    )
    promise.then(
      (value) => {
        clearTimeout(timer)
        resolve(value)
      },
      (error) => {
        clearTimeout(timer)
        reject(error)
      },
    )
  })
}

class AuthApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public data?: AuthError
  ) {
    super(message)
    this.name = 'AuthApiError'
  }
}

async function authFetch<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const url = `${API_URL}/auth${endpoint}`

  const headers: HeadersInit = {
    'Content-Type': 'application/json',
    ...options.headers,
  }

  // Add auth header if we have an access token
  const accessToken = tokenStorage.getAccessToken()
  if (accessToken) {
    ;(headers as Record<string, string>)['Authorization'] = `Bearer ${accessToken}`
  }

  const response = await fetch(url, {
    ...options,
    headers,
  })

  if (!response.ok) {
    let data: AuthError | undefined
    try {
      data = await response.json()
    } catch {
      // Ignore JSON parse errors
    }
    throw new AuthApiError(
      data?.error || data?.detail || `Request failed with status ${response.status}`,
      response.status,
      data
    )
  }

  return response.json()
}

/**
 * #426: how many times a retryable sign-out answer gets one more chance.
 * "A bounded retry or two" — two, so a 503 must persist through three
 * attempts before it is the honest "the server could not revoke".
 */
const LOGOUT_RETRIES = 2

/**
 * #426: the pause between logout attempts. A heartbeat, not a wait: the
 * #164 hygiene throttle is 30/min (one token every two seconds), so a burst
 * of immediate retries would land in the same window and rescue nothing;
 * a full minute of waiting would turn the sign-out click into a hang.
 */
const LOGOUT_RETRY_DELAY_MS = 2_500

/**
 * The outcome of a sign-out, as the SERVER confirmed it (#426).
 *
 * `revoked: false` is reserved for the two cases where the refresh token may
 * stay live for its full seven-day lifetime: the server answered 503 (it
 * tried and could not revoke) or never answered at all. A 200 whose body
 * says `revoked: false` (invalid, expired or already-blacklisted token) is a
 * SUCCESS here — the logout's own postcondition, "this session does not
 * work", already holds.
 */
export interface LogoutOutcome {
  revoked: boolean
}

export const authApi = {
  /**
   * Register a new user.
   */
  async register(data: RegisterData): Promise<AuthResponse> {
    const response = await authFetch<AuthResponse>('/register/', {
      method: 'POST',
      body: JSON.stringify(data),
    })
    tokenStorage.setTokens(response.tokens.access, response.tokens.refresh)
    return response
  },

  /**
   * Login with email and password.
   */
  async login(credentials: LoginCredentials): Promise<AuthResponse> {
    const response = await authFetch<AuthResponse>('/login/', {
      method: 'POST',
      body: JSON.stringify(credentials),
    })
    tokenStorage.setTokens(response.tokens.access, response.tokens.refresh)
    return response
  },

  /**
   * Logout and blacklist the refresh token.
   *
   * The answer is READ, not assumed (#426): a revocation the server did not
   * confirm is reported through the outcome so the sign-in screen can say
   * so — the user must never see a completed sign-out while the token stays
   * live.
   */
  async logout(): Promise<LogoutOutcome> {
    // Both tokens are captured BEFORE invalidating. `authFetch` only sends an
    // Authorization header when one is in memory, so clearing first made the
    // request arrive unauthenticated: the server answered 401 and never
    // blacklisted the refresh token, leaving it usable for its full seven-day
    // lifetime after the user signed out.
    const refreshToken = tokenStorage.getRefreshToken()
    const accessToken = tokenStorage.getAccessToken()

    // Invalidate on the way in, not in the `finally`. The credentials used to
    // survive the whole round trip, so a 401 arriving mid-flight started a
    // fresh refresh that wrote them straight back.
    sessionGeneration += 1
    refreshInFlight = null
    tokenStorage.clearTokens()

    /*
      #426: a bounded retry window — a retry or two, a second apart.

      The 429 is the throttle (#164 hygiene, 30/min): transient by nature,
      so the client retries it automatically rather than alarming the user
      over a blip that recovers. The 503 shares the window because the
      contract's own sentence is "a 503 that PERSISTS after the retry
      window" — an infrastructure failure may be a blip (the DB catch that
      just failed can be back a second later), and only one that survives
      all three attempts is the server's considered "I could not revoke".
      No other status retries: a 4xx answer is the server speaking, not a
      hiccup to sleep off, and there is no shared retry machinery to reuse
      — `request`'s retry is 401-with-a-fresh-token, a different mechanism
      for a different failure.

      A transport failure (`fetch` rejecting) needs no retry and gets none:
      the request never got an answer, and hammering an unreachable server
      is the outage amplification the #162 wave taught this layer to avoid.
      It is, however, the same honesty as a 503 (#426): nobody revoked
      anything, so the answer is "not revoked" — worth neither an error to
      the user who asked to leave, nor a silent "completed" fiction about
      the server. The local session is already gone; the outcome is what
      the sign-in screen will say about the token's real state.

      The backend revokes by possession (issue 164): the refresh token in the
      body is the credential, and an expired access token in the Authorization
      header no longer stops the revocation (the endpoint runs no
      authenticator).
    */
    const post = (): Promise<Response | null> =>
      fetch(`${API_URL}/auth/logout/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        },
        body: JSON.stringify({ refresh: refreshToken }),
      }).catch(() => null)

    let response = await post()
    for (
      let retry = 0;
      response && (response.status === 429 || response.status === 503) && retry < LOGOUT_RETRIES;
      retry += 1
    ) {
      await new Promise((resolve) => setTimeout(resolve, LOGOUT_RETRY_DELAY_MS))
      response = await post()
    }

    /*
      #426 round 2 (JD-A-001/JD-B-004): the answer is honest about what it
      knows. The first cut returned revoked:true for EVERY non-503/429
      status — a 502/504 from the reverse proxy (the backend container
      down or restarting; the request never reached the view) counted as
      a completed revocation. Now: any non-ok response, and any transport
      failure, mean the server did not confirm — revoked:false. A 200 is a
      completed sign-out, including the view's own idempotent case
      (revoked:false on an expired or already-blacklisted token —
      nothing left to revoke), so the outcome field means "treated as a
      completed sign-out", not "the server literally blacklisted a live
      token" (JD-B-004's naming note).
    */
    if (!response || !response.ok) {
      return { revoked: false }
    }
    return { revoked: true }
  },

  /**
   * Refresh the access token using the refresh token.
   */
  async refreshToken(): Promise<{ access: string }> {
    // Callers that arrive while a refresh is running await that one rather
    // than presenting the same token again.
    if (refreshInFlight) return withTimeout(refreshInFlight)

    const startedUnder = sessionGeneration

    /*
      #160: one origin-wide refresh at a time. The #122 coalescing above
      is per-TAB (this module's variable) — two tabs are two processes that
      share credentials in localStorage and nothing else, and with rotation
      + blacklisting the surviving 1-in-8 expulsion is a cross-tab
      collision. The Web Locks API lock covers the WHOLE refresh cycle —
      presenting the token, the request, and the write of the rotated
      tokens — because the window the issue measured is precisely "between
      receiving the token and saving it". Where navigator.locks does not
      exist, the fallback is today's behavior exactly (the #122
      retry-with-wait): degrading to closing the session is forbidden by
      the contract, and never happens — the absence of a lock is the
      pre-lock status quo, not a failure.

      The lock's WAIT is bounded: an AbortController times the acquisition,
      so a hung holder (a tab that acquired the lock and froze before
      releasing) cannot hang every other tab of the origin waiting for it —
      the #122 lesson carried to the cross-tab plane. A caller whose wait
      aborts proceeds WITHOUT the lock (last resort, same as the fallback):
      better a rare retry race than a permanently wedged tab.
    */
    const withOriginLock = async (
      attempt: () => Promise<{ access: string }>,
    ): Promise<{ access: string }> => {
      const locks =
        typeof navigator !== 'undefined'
          ? (navigator as { locks?: { request: LockRequest } }).locks
          : undefined
      if (!locks) return attempt()

      const controller = new AbortController()
      const timer = setTimeout(() => controller.abort(), REFRESH_TIMEOUT_MS)
      try {
        return (await locks.request(
          'pyaglogen3d-refresh',
          { signal: controller.signal },
          /*
            The timer stops the moment the lock is GRANTED (round-1 rows
            JD-A-001/JD-B-001, ledger b42f0bb6): the signal measures ONLY the
            acquisition wait. With the timer living until the finally, an
            attempt that legitimately ran longer than REFRESH_TIMEOUT_MS
            and failed (a slow 5xx, a drop after the server rotated the
            token) entered the catch with aborted===true, was misclassified
            as a wait timeout, and was silently re-run OUTSIDE the lock —
            presenting the now-blacklisted token and ending the session on
            the slow-failure path, the exact class this change removes.
            The Web Locks spec: aborting after grant does not affect the
            request; the attempt's own rejection propagates — and now it
            propagates classified as what it is.
          */
          async () => {
            clearTimeout(timer)
            return attempt()
          },
        )) as { access: string }
      } catch (err) {
        if (controller.signal.aborted) {
          // The lock wait timed out — not the session's fault. Proceed
          // without the lock (the fallback path): the attempt may still
          // collide and retry, which is the pre-lock behavior, never an
          // expulsion for waiting.
          return attempt()
        }
        throw err
      } finally {
        clearTimeout(timer)
      }
    }

    const run = (async () => {
      // `allowRetry` is what bounds recovery to a single extra attempt: a
      // credential the server keeps rejecting has to end the session promptly
      // instead of looping.
      const attempt = async (allowRetry: boolean): Promise<{ access: string }> => {
        // Checked on the way in, not only before writing. A refresh born in a
        // previous session would otherwise present the NEW session's token on
        // retry, get it rotated by the server, and then discard the answer —
        // leaving a blacklisted token in storage and killing the session that
        // had just started.
        if (sessionGeneration !== startedUnder) {
          throw new AuthApiError('Session ended while refreshing', 401)
        }

        const presented = tokenStorage.getRefreshToken()
        if (!presented) {
          // No session to end: a visitor who never signed in must not be
          // told theirs expired, and a sign-out in progress has already
          // decided this.
          throw new AuthApiError('No refresh token available', 401)
        }

        /*
          #160 (round-1 row JD-B-003, ledger b42f0bb6): the in-lock fetch gets
          its own bound. A request stalled past every timeout (a TCP black
          hole) would otherwise hold the origin-wide lock for minutes while
          every other tab's wait aborts into the unlocked fallback — the
          cross-tab window silently reopened origin-wide for the whole
          stall. The bound is the same REFRESH_TIMEOUT_MS the rest of the
          cycle lives by: the request cannot outlive the cycle it serves.
          AbortSignal.timeout ships wherever navigator.locks does; where it
          does not exist, the fetch behaves as today (that environment is
          the no-locks fallback already).
        */
        const inLockSignal =
          typeof AbortSignal !== 'undefined' &&
          typeof AbortSignal.timeout === 'function'
            ? AbortSignal.timeout(REFRESH_TIMEOUT_MS)
            : undefined
        const response = await fetch(`${API_URL}/auth/token/refresh/`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh: presented }),
          ...(inLockSignal ? { signal: inLockSignal } : {}),
        })

        if (!response.ok) {
          // Only the server saying "this credential is no good" can end a
          // session. A 5xx says the server is unwell, which is not the same
          // claim, and discarding credentials over it turns an outage into a
          // logout.
          const credentialRejected = response.status === 401 || response.status === 403
          if (!credentialRejected) {
            throw new AuthApiError('Token refresh failed', response.status)
          }

          // A rejection whose token has since been replaced in storage means
          // another refresh rotated it underneath this one: our own
          // concurrency, not a revoked credential. Retry with what is current.
          const current = tokenStorage.getRefreshToken()
          if (allowRetry && current && current !== presented) {
            return attempt(false)
          }

          tokenStorage.clearTokens()
          endSession()
          throw new AuthApiError('Token refresh failed', response.status)
        }

        const data = await response.json()

        // The user may have signed out while this was travelling. Writing now
        // would restore both the tokens and the cookie the route middleware
        // reads, putting them back inside the application they just left.
        if (sessionGeneration !== startedUnder) {
          throw new AuthApiError('Session ended while refreshing', 401)
        }

        tokenStorage.setAccessToken(data.access)

        // If we got a new refresh token (rotation enabled), save it
        if (data.refresh) {
          tokenStorage.setRefreshToken(data.refresh)
        }

        return data
      }

      // A transport failure never reaches the checks above, and must not:
      // the request never got an answer, so it says nothing about the
      // credential. It propagates with the credentials untouched.
      //
      // #160: the WHOLE cycle — present, request, write — runs inside the
      // origin-wide lock when the Web Locks API exists: the second tab
      // reads storage only after the first tab's write, which removes the
      // cross-tab window the 1-in-8 collision measured.
      return withOriginLock(() => attempt(true))
    })()

    // The slot holds the request itself, not the bounded wait: a caller whose
    // wait expires must not take the request down with it, because the server
    // may already have rotated the token.
    //
    // Released whether it succeeds or fails. A slot that is never released
    // would leave the context unable to refresh again, which is a worse
    // failure than the one being fixed.
    // Released only if the slot is still this run's. A run abandoned by a
    // sign-out can settle long after a new session opened its own slot;
    // clearing unconditionally would wipe that one, and the next caller would
    // start a second refresh with the same token — rebuilding the collision
    // this change exists to remove.
    const shared: Promise<{ access: string }> = run.finally(() => {
      if (refreshInFlight === shared) refreshInFlight = null
    })
    refreshInFlight = shared

    return withTimeout(shared)
  },

  /**
   * Get the current user's profile.
   */
  async getMe(): Promise<User> {
    return authFetch<User>('/me/')
  },

  /**
   * Update the current user's profile.
   */
  async updateMe(data: UpdateProfileData): Promise<User> {
    return authFetch<User>('/me/', {
      method: 'PATCH',
      body: JSON.stringify(data),
    })
  },

  /**
   * Change the current user's password.
   */
  async changePassword(data: ChangePasswordData): Promise<{ message: string }> {
    return authFetch('/change-password/', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  /**
   * Verify email with token.
   */
  async verifyEmail(token: string): Promise<{ message: string }> {
    return authFetch('/verify-email/', {
      method: 'POST',
      body: JSON.stringify({ token }),
    })
  },

  /**
   * Resend verification email.
   */
  async resendVerification(email: string): Promise<{ message: string }> {
    return authFetch('/resend-verification/', {
      method: 'POST',
      body: JSON.stringify({ email }),
    })
  },

  /**
   * Get OAuth login URL for a provider.
   */
  getOAuthUrl(provider: 'google' | 'github'): string {
    const baseUrl = API_URL.replace('/api/v1', '')
    return `${baseUrl}/accounts/${provider}/login/`
  },
}

export { AuthApiError }
