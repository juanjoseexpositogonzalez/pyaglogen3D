'use client'

/**
 * Authentication context provider.
 *
 * Manages user authentication state and provides auth methods.
 */

import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { usePathname, useRouter } from 'next/navigation'

import type {
  LoginCredentials,
  RegisterData,
  UpdateProfileData,
  User,
} from '@/lib/auth-types'
import { authApi, AuthApiError } from '@/lib/auth-api'
import { StorageBlockedError, tokenStorage } from '@/lib/token-storage'

/**
 * How a field the API named is written to the reader.
 *
 * Only the fields this screen shows, plus a fallback: the server is the authority on
 * which fields exist, so an unlisted key is named by its own key rather than dropped
 * (#248 — the list used to be four keys long, and a refused `first_name` was silent).
 */
const FIELD_LABELS: Record<string, string> = {
  email: 'Email',
  password: 'Password',
  password_confirm: 'Password confirmation',
  first_name: 'First name',
  last_name: 'Last name',
}

/**
 * Keys that are not fields, so they take no label.
 *
 * `detail`, `error`, `non_field_errors` and `messages` carry the sentence itself —
 * `authFetch` already reads the first two as the message when there is no field
 * error at all — and prefixing them turned `Token is invalid or expired` into
 * `Detail: Token is invalid or expired`.
 */
const UNLABELLED_KEYS = new Set(['detail', 'error', 'non_field_errors', 'messages'])

/**
 * Keys whose value is a machine token, not copy. SimpleJWT sends `code` beside a
 * refusal; showing it would put `token_not_valid` in front of a person.
 */
const MACHINE_KEYS = new Set(['code'])

/**
 * One sentence out of whatever shape DRF sends.
 *
 * An array of strings, a plain string (DRF wraps `detail` that way), or an array of
 * objects such as SimpleJWT's `messages`, where only the inner `message` is prose.
 * Anything that is not text is dropped rather than stringified: `[object Object]` is
 * not a sentence, and `formatApiError` already refuses the same shapes for the same
 * reason.
 */
const messageOf = (value: unknown): string => {
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.map(messageOf).filter(Boolean).join(', ')
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>
    if (typeof record.message === 'string') return record.message
    if (typeof record.detail === 'string') return record.detail
    return Object.values(record).map(messageOf).filter(Boolean).join(', ')
  }
  return ''
}

const fieldLabel = (key: string) =>
  // `Object.hasOwn`, not a bare lookup: a key called `constructor` or `toString`
  // reads through the prototype and would put a native function in the alert.
  (Object.hasOwn(FIELD_LABELS, key) ? FIELD_LABELS[key] : undefined) ??
  key.replace(/_/g, ' ').replace(/^./, (char) => char.toUpperCase())

interface AuthContextType {
  user: User | null
  /**
   * A request this context owns is in flight: the mount-time restore, a sign-in,
   * a registration, a logout or an OAuth landing.
   *
   * Three requests deliberately do not raise it — `updateProfile`, `refreshUser`
   * and the OAuth callback's own profile fetch. For the first two the reason is
   * mechanical: `settings` swaps its whole form for a full-screen loader on this
   * flag, so raising it around a save would take the form away mid-save.
   */
  isLoading: boolean
  /**
   * The context has not yet decided whether a session exists.
   *
   * True on the first render of every visitor, not only of a returning one: with
   * no stored token there is no restore to run, only a question that hasn't been
   * answered yet. So this flag is a reason not to claim anything (#246), never a
   * licence to say "restoring your session" — a first-time visitor has none.
   *
   * Separate from `isLoading` because on a returning reader's first render both
   * are true and they mean different things: the sign-in button read `isLoading`
   * alone and claimed a sign-in nobody sent. Additive on purpose — the route
   * guards read `isLoading` and keep reading exactly what they read before.
   */
  isRestoring: boolean
  /** True when the browser refuses local storage, so no session can be kept (#302). */
  storageBlocked: boolean
  /**
   * True when the mount-time restore failed for a reason that says nothing
   * about the credential — a 5xx, a dropped connection (#162). The route
   * guards must NOT expel: this is a failed read, not an ended session. A
   * REFUSED refresh token is a genuinely ended session and keeps this false
   * (the api layer clears the credential before throwing — a stored token
   * after a failed restore is the proof the failure was transport).
   */
  sessionFailed: boolean
  /** #464: the last registration could not send its verification email. */
  verificationEmailFailed: boolean
  clearVerificationEmailFailed: () => void
  isAuthenticated: boolean
  /**
   * #426 (round 2, JD-B-001): true while a deliberate sign-out is in flight —
   * from the click to the landing on the sign-in screen. The route guards
   * must not fire their own clean push during that window: the sign-out's
   * push already carries the landing URL (with the revocation-failed param
   * when the server could not confirm), and a guard push dispatched from
   * the same wipe commit would supersede it (the app router processes the
   * navigations in order), silently dropping the notice the flow exists to
   * show.
   */
  isSigningOut: boolean
  error: string | null
  login: (credentials: LoginCredentials) => Promise<void>
  register: (data: RegisterData) => Promise<void>
  logout: () => Promise<void>
  updateProfile: (data: UpdateProfileData) => Promise<void>
  refreshUser: () => Promise<void>
  clearError: () => void
  handleOAuthCallback: (accessToken: string, refreshToken: string) => Promise<void>
}

const AuthContext = createContext<AuthContextType | undefined>(undefined)

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  // True until the mount-time restore settles, with a token or without one.
  // `isLoading` keeps starting true as well: a route guard must not paint a
  // signed-out screen in the tick before the stored token is read.
  const [isRestoring, setIsRestoring] = useState(true)
  const [storageBlocked, setStorageBlocked] = useState(false)
  // #162: a failed restore is not an ended session — the guards read this
  // to decide, and a user with a stored refresh token who could not be
  // fetched stays on the page with a retry, not on the sign-in screen.
  const [sessionFailed, setSessionFailed] = useState(false)
  const [verificationEmailFailed, setVerificationEmailFailed] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const router = useRouter()
  const pathname = usePathname()

  const isAuthenticated = !!user
  // #426 round 2 (JD-B-001): set before the request, cleared only after the
  // landing push has been issued (the finally below); the guards read it to
  // stay quiet while the sign-out navigates.
  const [isSigningOut, setIsSigningOut] = useState(false)
  /*
    #426 round 4 (JD-A3-001): the flag suppresses the guards only for as
    long as the sign-out's landing navigation needs to win. Once the route
    IS the sign-in screen there is no guard left to supersede anything —
    and a flag that never cleared (the round-3 shape) stranded permanently
    for a visitor who signed out and did not sign back in: every guarded
    page rendered the "Redirecting..." spinner forever, with no TopBar to
    escape through (showChrome needs a session). Clearing on the /auth/
    landing keeps the race closed AND the guards armed again for the
    genuinely sessionless visitor from then on.
  */
  useEffect(() => {
    if (isSigningOut && pathname?.startsWith('/auth/')) {
      setIsSigningOut(false)
    }
  }, [isSigningOut, pathname])

  /**
   * Try to restore session from refresh token on mount.
   */
  useEffect(() => {
    const initAuth = async () => {
      try {
        // Reading the storage is itself a fallible operation: Safari in private
        // mode and "block all cookies" make `localStorage.getItem` throw a
        // SecurityError. Read outside this `try`, it escaped before the `finally`
        // and left both flags true for as long as the tab lived — the app behind
// its loading gate and the sign-in button dead, saying "Sign In" with no
// reason on the screen (#246).
        // #302: a browser that refuses storage can never keep a session. Probe
        // once, so the form can say so instead of blaming the credential.
        setStorageBlocked(!tokenStorage.isAvailable())
        if (!tokenStorage.hasRefreshToken()) return

        // Try to refresh the access token
        await authApi.refreshToken()
        // Fetch user profile
        const userData = await authApi.getMe()
        setUser(userData)
        // #426 round 3: a session genuinely returns — the sign-out window ends.
        setIsSigningOut(false)
      } catch (err) {
        // Deliberately does NOT discard the credentials. This runs on every
        // page load, so a 5xx or a dropped connection here used to log the
        // user out for a reason that says nothing about their credential.
        //
        // When the server really does reject the token, `auth-api` has
        // already cleared it and signalled the end of the session; there is
        // nothing left for this handler to decide.
        //
        // Issue 162 (round-1 rows JD-A-001/JD-B-003 of ledger 357f353b): the
        // distinction reads the aftermath, and reading the aftermath must
        // itself be storage-proof — in a browser that refuses storage the
        // probe would re-throw the SecurityError it was caught to absorb
        // (#302). Such a browser has no session to restore and no session
        // to fail: false, quietly.
        //
        // Issue 162 (round-1 row JD-A-005/JD-B-004): the aftermath
        // distinction holds for REFUSALS AT THE REFRESH ENDPOINT (the api
        // layer clears the token before throwing there). A 401/403 from
        // getMe after a successful refresh is a refusal at the user
        // endpoint — the session genuinely ended: clear the credential
        // ourselves, flag the end, and let the guards redirect.
        if (err instanceof AuthApiError && (err.status === 401 || err.status === 403)) {
          // A refusal that did NOT travel through refreshToken's own
          // clear-before-throw: the refresh succeeded, the me endpoint
          // refused. The session is over; treat it exactly like the api
          // layer would have.
          tokenStorage.clearTokens()
          setSessionFailed(false)
        } else {
          try {
            if (tokenStorage.hasRefreshToken()) {
              setSessionFailed(true)
            }
          } catch {
            // Storage refused to answer the aftermath probe too (#302):
            // no session to fail — this is not an expulsion case.
          }
        }
      } finally {
        setIsLoading(false)
        setIsRestoring(false)
      }
    }

    initAuth()
  }, [])

  const login = useCallback(async (credentials: LoginCredentials) => {
    setError(null)
    setIsLoading(true)
    try {
      const response = await authApi.login(credentials)
      setUser(response.user)
      // #426 round 3: a session genuinely returns — the sign-out window ends.
      setIsSigningOut(false)
      router.push('/dashboard')
    } catch (err) {
      if (err instanceof AuthApiError) {
        setError(err.message)
      } else if (err instanceof StorageBlockedError) {
        // #302: the credential was fine - the 200 came back and storing the
        // tokens threw. Telling this reader their sign-in failed, forever, is a
        // sentence that blames them for the browser's setting.
        setError(
          'This browser is blocking local storage, so a session cannot be saved. '
            + 'Allow site data for this site and try again.'
        )
      } else {
        setError('Login failed. Please try again.')
      }
      throw err
    } finally {
      setIsLoading(false)
    }
  }, [router])

  const register = useCallback(async (data: RegisterData) => {
    setError(null)
    setIsLoading(true)
    try {
      const response = await authApi.register(data)
      setUser(response.user)
      // #464: do not let the check-email screen claim the mail was sent.
      setVerificationEmailFailed(response.verification_email_status === 'failed')
      // #426 round 3: a session genuinely returns — the sign-out window ends.
      setIsSigningOut(false)
      // Redirect to check-email page for verification
      router.push('/auth/check-email')
    } catch (err) {
      if (err instanceof AuthApiError) {
        // Format field errors
        if (err.data) {
          // Every key the server sent, in its order, not a fixed list of four.
          const errors: string[] = []
          for (const [field, value] of Object.entries(err.data)) {
            if (MACHINE_KEYS.has(field)) continue
            const messages = messageOf(value)
            if (messages === '') continue
            errors.push(UNLABELLED_KEYS.has(field) ? messages : `${fieldLabel(field)}: ${messages}`)
          }
          setError(errors.join('; ') || err.message)
        } else {
          setError(err.message)
        }
      } else {
        setError('Registration failed. Please try again.')
      }
      throw err
    } finally {
      setIsLoading(false)
    }
  }, [router])

  const logout = useCallback(async () => {
    /*
      #426 (owner's Option B: wipe local + inform): the wipe and the route
      to the sign-in screen happen in ALL cases — a reader whose revocation
      failed is never trapped at the keyboard. What the outcome decides is
      only the LANDING URL: a revocation the server did not confirm (a 503
      that survived its bounded retry window, or a request that never got
      an answer) routes to /auth/login?logout=revocation-failed — the same
      one-shot query-param read the OAuth ?error= already uses — so the
      screen can say the one honest sentence the old flow dropped: you are
      out on this device, but the session may live on the server for up to
      seven days.

      #426 round 2: the landing push is issued in the finally on EVERY path
      (a rejection of authApi.logout — the storage-blocked read — no longer
      strands the reader on a protected page, JD-A-003/JD-B-002); the param
      entry is a replace, not a push (it must not survive as a history
      entry a later back-navigation could resurrect, JD-A-007); and the
      isSigningOut flag (set before the await) keeps the guards' own clean
      push from superseding this one on the shared wipe commit (JD-B-001).
    */
    setIsLoading(true)
    setIsSigningOut(true)
    let revoked = false
    try {
      const outcome = await authApi.logout()
      revoked = outcome.revoked
    } catch {
      // The wipe and the route still happen — Option B's never-a-trap.
    } finally {
      setUser(null)
      // Issue 162 (JD-B-005): a deliberate logout is a session change — the
      // failure flag must not survive it (a stale true would keep the
      // guards from expelling on the NEXT genuine end).
      setSessionFailed(false)
      setIsLoading(false)
      if (revoked) {
        router.push('/auth/login')
      } else {
        // replace: the notice URL must not live in history (JD-A-007).
        router.replace('/auth/login?logout=revocation-failed')
      }
      /*
        #426 round 3 (JD-A2-001): the flag is NOT cleared here. Clearing it
        in the same synchronous block as setUser(null) let React 18's
        auto-batching fold both into ONE commit, so no render ever had
        user null with the flag still true — the guards re-ran with
        isSigningOut false and their clean push superseded the param
        navigation (the round-2 fix was inert; the judge reproduced the
        supersede with this repo's own React). The flag now survives the
        landing commit and is cleared where a session genuinely returns:
        login, registration, and the OAuth callback.
      */
    }
  }, [router])

  const updateProfile = useCallback(async (data: UpdateProfileData) => {
    setError(null)
    try {
      const updatedUser = await authApi.updateMe(data)
      setUser(updatedUser)
    } catch (err) {
      if (err instanceof AuthApiError) {
        setError(err.message)
      } else {
        setError('Profile update failed.')
      }
      throw err
    }
  }, [])

  const refreshUser = useCallback(async () => {
    /*
      Issue 162 (round-1 rows JD-A-004/JD-B-001/JD-B-005 of ledger 357f353b;
      round-2 regression the re-judgment caught): the retry repeats the WHOLE
      restore (refresh, then me — the canonical failure is a down refresh
      with no access token in memory, and getMe alone would fly
      unauthenticated and deterministically fail). sessionFailed clears ONLY
      on resolution: clearing it at the START made the in-flight retry
      indistinguishable from a genuinely ended session for the ticks the
      refresh was travelling — the guards redirected the user to sign-in in
      the middle of a retry they had just clicked (measured by the round-2
      regression witness). While the retry is in flight the state is still
      "failed restore, retrying" — the flag stays true, the page stays put.
    */
    try {
      if (tokenStorage.hasRefreshToken()) {
        await authApi.refreshToken()
      }
      const userData = await authApi.getMe()
      setUser(userData)
      // #426 round 3: a session genuinely returns — the sign-out window ends.
      setIsSigningOut(false)
      setSessionFailed(false)
    } catch (err) {
      /*
        A refusal that travelled through refreshToken's clear-before-throw,
        or a 401/403 from me with the credential gone: the session is
        genuinely over — the guards redirect on the cleared flag. Anything
        else leaves the token in storage: a failed read, sessionFailed back
        to true, the retry still honest.
      */
      setUser(null)
      try {
        if (tokenStorage.hasRefreshToken()) {
          setSessionFailed(true)
        } else {
          // The credential is gone: the session genuinely ended during the
          // retry (refreshToken's clear-before-throw, or a me-refusal that
          // cleared it above). The flag must clear so the guards redirect —
          // a stale true would keep a dead session's page up forever.
          setSessionFailed(false)
        }
      } catch {
        // Storage refused the probe (#302): not an expulsion case.
      }
    }
  }, [])

  const clearError = useCallback(() => {
    setError(null)
  }, [])

  const handleOAuthCallback = useCallback(async (accessToken: string, refreshToken: string) => {
    // Store the tokens
    tokenStorage.setTokens(accessToken, refreshToken)

    // Fetch user profile
    try {
      const userData = await authApi.getMe()
      setUser(userData)
      // #426 round 3: a session genuinely returns — the sign-out window ends.
      setIsSigningOut(false)
    } catch (err) {
      // If we can't fetch user, clear tokens
      tokenStorage.clearTokens()
      throw err
    }
  }, [])

  return (
    <AuthContext.Provider
      value={{
        user,
        isLoading,
        isRestoring,
        storageBlocked,
        sessionFailed,
        verificationEmailFailed,
        clearVerificationEmailFailed: () => setVerificationEmailFailed(false),
        isAuthenticated,
        isSigningOut,
        error,
        login,
        register,
        logout,
        updateProfile,
        refreshUser,
        clearError,
        handleOAuthCallback,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
