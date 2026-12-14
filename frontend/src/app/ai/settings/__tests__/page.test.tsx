/**
 * AI provider settings migrated onto the design-system kit (issue #183, slice 2).
 *
 * Asserted through what a reader can perceive — headings, labels, roles,
 * messages, empty states — plus two things the page has to keep regardless of
 * how it is built: it draws no navigation or page frame of its own, and it
 * carries no colour literal.
 *
 * The page manages API keys, so the tests also pin the one property that
 * matters: the key is collected in a password field and travels to the API,
 * but it is never rendered back as page text.
 *
 * Plain matchers only: this repository's vitest setup does not load
 * @testing-library/jest-dom.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import React from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { mockPush, mockUseAuth, mockAiApi, mockRefreshUser } = vi.hoisted(() => ({
  mockPush: vi.fn(),
  mockUseAuth: vi.fn(),
  mockRefreshUser: vi.fn(),
  mockAiApi: {
    checkAccess: vi.fn(),
    listProviders: vi.fn(),
    createProvider: vi.fn(),
    deleteProvider: vi.fn(),
    testProvider: vi.fn(),
    refreshModels: vi.fn(),
    updateProvider: vi.fn(),
    setDefaultProvider: vi.fn(),
  },
}))

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: mockPush, replace: vi.fn() }),
}))

vi.mock('@/contexts/AuthContext', () => ({
  useAuth: () => mockUseAuth(),
}))

vi.mock('@/lib/ai-api', () => ({
  aiApi: mockAiApi,
}))

import AISettingsPage from '../page'

const provider = (overrides: Record<string, unknown> = {}) => ({
  id: 'p1',
  provider: 'anthropic',
  model_name: 'claude-sonnet-4-20250514',
  is_default: true,
  is_active: true,
  available_models: [],
  models_refreshed_at: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  ...overrides,
})

const sourceOf = async () => {
  const { readFileSync } = await import('node:fs')
  const { join } = await import('node:path')
  return readFileSync(join(process.cwd(), 'src/app/ai/settings/page.tsx'), 'utf8')
}

const addProviderButtons = () =>
  screen.getAllByRole('button', { name: /^add provider$/i })

describe('AI Settings', () => {
  beforeEach(() => {
    mockUseAuth.mockReturnValue({
      user: { id: 'u1', email: 'ada@example.com' },
      isLoading: false,
    })
    mockAiApi.checkAccess.mockResolvedValue({ has_access: true, reason: 'staff' })
    mockAiApi.listProviders.mockResolvedValue({ results: [provider()] })
  })

  /*
    #419 (applied here with #428): vitest runs a file's own afterEach before
    the setup's global RTL cleanup, so under load a late flush from the
    previous test could record a call AFTER the count was cleared and the
    next test would see it. Clearing in beforeEach instead resets history
    only after the previous test's teardown has flushed.
  */
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('draws no navigation of its own: the shell owns the only one', async () => {
    const { container } = render(<AISettingsPage />)
    await screen.findByRole('heading', { level: 1, name: /ai settings/i })

    // Not "renders no <header>": the kit's own PageHeader is a <header>, so that
    // assertion would fail for the wrong reason. A <nav> is what a screen
    // growing its own navigation looks like, and the shell draws the only one
    // this route gets. Asserted after the screen has loaded, so the loading
    // branch cannot satisfy it.
    expect(container.querySelector('nav')).toBeNull()
  })

  it('sends a session-less visitor to the sign-in screen, because the shell leaves this route chromeless', async () => {
    // `/ai/settings` is not in `middleware.ts`'s protectedRoutes, and the shell
    // paints no rail and no top bar without a session, so the redirect in this
    // page's effect is the only way out of the screen. Nothing else pins it:
    // with the effect deleted, every other test here stays green.
    mockUseAuth.mockReturnValue({ user: null, isLoading: false })
    render(<AISettingsPage />)

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith('/auth/login'))
  })

  it('draws no page frame of its own: the shell owns the gutter and the padding', async () => {
    const { container } = render(<AISettingsPage />)
    await screen.findByRole('heading', { level: 1, name: /ai settings/i })
    const source = await sourceOf()

    expect(container.querySelector('main')).toBeNull()
    expect(source).not.toMatch(/\bcontainer\b/)
  })

  it('titles the page once, at level 1', async () => {
    render(<AISettingsPage />)

    expect(
      await screen.findByRole('heading', { level: 1, name: /ai settings/i }),
    ).toBeTruthy()
  })

  it('gates the settings behind the access check, without loading providers', async () => {
    mockAiApi.checkAccess.mockResolvedValue({
      has_access: false,
      reason: 'not_granted',
    })
    render(<AISettingsPage />)

    expect(
      await screen.findByRole('heading', { level: 2, name: /access required/i }),
    ).toBeTruthy()
    // #428 regression guard: the genuinely-not-entitled path keeps its
    // wording verbatim — the session-failure fix must not blur it.
    expect(screen.getByText(/not enabled for your account/i)).toBeTruthy()
    expect(mockAiApi.listProviders).not.toHaveBeenCalled()
  })

  it('names a failed restore instead of the entitlement dead end, and retries through refreshUser (#428)', async () => {
    // #428: during a restore-failed outage (5xx, credentials intact) the
    // access check fails too, and the old gate read that failure as an
    // entitlement answer — telling a user with live AI access to go ask an
    // administrator. The failure is the session's, and it must be named as
    // such (the dashboard's issue-162 pattern), with a retry wired to the
    // context — not the "Access Required" dead end.
    mockAiApi.checkAccess.mockRejectedValue(new Error('Service unavailable'))
    mockUseAuth.mockReturnValue({
      user: null,
      isLoading: false,
      sessionFailed: true,
      refreshUser: mockRefreshUser,
    })
    render(<AISettingsPage />)

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toMatch(
      /could not be reached|answered with an error/i,
    )
    expect(
      screen.queryByRole('heading', { level: 2, name: /access required/i }),
    ).toBeNull()
    // #428 round 2 (JD-B-004): the misleading sentence the issue quotes is
    // absent too, not just the heading.
    expect(screen.queryByText(/contact an administrator/i)).toBeNull()
    // #428 round 2 (JD-A-001): the #162 expulsion suppression is pinned —
    // deleting `!sessionFailed` from the guard is the mutation this catches.
    expect(mockPush).not.toHaveBeenCalledWith('/auth/login')
    fireEvent.click(screen.getByRole('button', { name: /try again/i }))
    expect(mockRefreshUser).toHaveBeenCalledTimes(1)
  })

  it('a retry that reveals a dead session holds the redirecting screen, not the entitlement dead end (#428)', async () => {
    // #428 round 3 (JD-A2-001/JD-B2-001): same contract as the assistant
    // page — the `!user` branch holds the redirecting screen; the
    // entitlement refusal never paints on the way out.
    let settled = false
    mockRefreshUser.mockImplementation(async () => {
      settled = true
    })
    mockUseAuth.mockImplementation(() =>
      settled
        ? { user: null, isLoading: false, sessionFailed: false, refreshUser: mockRefreshUser }
        : { user: null, isLoading: false, sessionFailed: true, refreshUser: mockRefreshUser },
    )
    mockAiApi.checkAccess.mockRejectedValue(new Error('401'))
    render(<AISettingsPage />)

    fireEvent.click(await screen.findByRole('button', { name: /try again/i }))
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith('/auth/login'))
    // The positive half (JD-A3-001): the redirecting screen is what the
    // user sees during the route swap.
    expect(screen.getByText(/redirecting to login/i)).toBeTruthy()
    expect(
      screen.queryByRole('heading', { level: 2, name: /access required/i }),
    ).toBeNull()
    expect(screen.queryByText(/contact an administrator/i)).toBeNull()
  })

  it('disables the retry while it is in flight — a double-click cannot race the restore (#428)', async () => {
    // #428 round 2 (JD-B-001/JD-A-004): single-use refresh tokens make a
    // second concurrent refresh arrive with the already-rotated token and
    // expel a session that was recovering. The button must go disabled (and
    // say so) for the whole retry.
    let resolveRefresh: () => void = () => {}
    mockRefreshUser.mockImplementation(
      () => new Promise<void>((r) => { resolveRefresh = r }),
    )
    mockUseAuth.mockReturnValue({
      user: null,
      isLoading: false,
      sessionFailed: true,
      refreshUser: mockRefreshUser,
    })
    render(<AISettingsPage />)

    const button = (await screen.findByRole('button', {
      name: /try again/i,
    })) as HTMLButtonElement
    fireEvent.click(button)
    const pending = screen.getByRole('button', { name: /retrying/i }) as HTMLButtonElement
    expect(pending.disabled).toBe(true)
    await act(async () => {
      resolveRefresh()
    })
    expect(mockRefreshUser).toHaveBeenCalledTimes(1)
    // #428 round 3 (JD-A2-002): the flag resets after the run — the control
    // must come back enabled.
    const again = screen.getByRole('button', { name: /try again/i }) as HTMLButtonElement
    expect(again.disabled).toBe(false)
  })

  it('recovers the settings after a successful retry re-runs the gate (#428)', async () => {
    // Wiring, not just the call: a retry that only called refreshUser would
    // strand the page on the failure callout with the access check's stale
    // answer. The auth double flips to a restored session once refreshUser
    // resolves, so a full recovery is observable: the gate re-runs and the
    // settings load.
    let restored = false
    mockRefreshUser.mockImplementation(async () => {
      restored = true
    })
    mockUseAuth.mockImplementation(() =>
      restored
        ? {
            user: { id: 'u1', email: 'ada@example.com' },
            isLoading: false,
            sessionFailed: false,
          }
        : {
            user: null,
            isLoading: false,
            sessionFailed: true,
            refreshUser: mockRefreshUser,
          },
    )
    // #428 round 2 (JD-A-002): session-sensitive access check — rejects during
    // the failed round, resolves only after the retry restored the session.
    // The recovery now requires checkAccess to be called twice.
    mockAiApi.checkAccess.mockImplementation(async () => {
      if (!restored) throw new Error('Service unavailable')
      return { has_access: true, reason: 'staff' }
    })
    render(<AISettingsPage />)

    fireEvent.click(await screen.findByRole('button', { name: /try again/i }))
    expect(
      await screen.findByRole('heading', { level: 1, name: /ai settings/i }),
    ).toBeTruthy()
    expect(mockAiApi.checkAccess).toHaveBeenCalledTimes(2)
  })

  it('offers the add form from the no-providers empty state', async () => {
    mockAiApi.listProviders.mockResolvedValue({ results: [] })
    render(<AISettingsPage />)

    expect(
      await screen.findByRole('heading', {
        level: 2,
        name: /no ai providers configured/i,
      }),
    ).toBeTruthy()

    const buttons = addProviderButtons()
    fireEvent.click(buttons[buttons.length - 1])

    expect(
      screen.getByRole('heading', { level: 2, name: /add ai provider/i }),
    ).toBeTruthy()
  })

  it('marks the account default with a worded pill, not colour alone', async () => {
    render(<AISettingsPage />)

    expect(await screen.findByText('Default')).toBeTruthy()
  })

  it('tests a provider and reports the result beside it', async () => {
    mockAiApi.testProvider.mockResolvedValue({
      success: true,
      message: 'Connection OK',
      models: null,
      refreshed_at: null,
    })
    render(<AISettingsPage />)

    fireEvent.click(
      await screen.findByRole('button', { name: 'Test connection' }),
    )

    expect(await screen.findByText('Connection OK')).toBeTruthy()
  })

  it('collects the key in a password field and sends it without rendering it back', async () => {
    mockAiApi.createProvider.mockResolvedValue(provider())
    render(<AISettingsPage />)

    await screen.findByRole('heading', { level: 1, name: /ai settings/i })
    fireEvent.click(addProviderButtons()[0])

    const keyInput = screen.getByLabelText(/api key/i) as HTMLInputElement
    // A password field keeps the key off a shoulder-surfer's screen and out
    // of a screen reader's readout.
    expect(keyInput.getAttribute('type')).toBe('password')

    // The value below is a synthetic fixture, not a credential.
    fireEvent.change(keyInput, { target: { value: 'fixture-token' } })

    const buttons = addProviderButtons()
    fireEvent.click(buttons[buttons.length - 1])

    await waitFor(() => expect(mockAiApi.createProvider).toHaveBeenCalled())
    expect(mockAiApi.createProvider.mock.calls[0][0]).toMatchObject({
      provider: 'anthropic',
      api_key: 'fixture-token',
      // A provider already exists, so the new one is not the default.
      is_default: false,
    })
    // The key never becomes page text.
    expect(document.body.textContent).not.toContain('fixture-token')
  })

  it('announces a failed provider load as an alert', async () => {
    mockAiApi.listProviders.mockRejectedValue(new Error('Network down'))
    render(<AISettingsPage />)

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Network down')
  })

  it('falls back to its own wording when the failure is not an Error', async () => {
    mockAiApi.listProviders.mockRejectedValue('nope')
    render(<AISettingsPage />)

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Failed to load providers')
  })

  it('carries no colour literal and no shadcn card or alert bridge', async () => {
    const source = await sourceOf()

    expect(source).not.toMatch(/#(?=[0-9a-fA-F]*[a-fA-F])[0-9a-fA-F]{3,8}\b/)
    expect(source).not.toMatch(/rgba?\(/)
    expect(source).not.toMatch(
      /\b(?:bg|text|border)-(?:yellow|green|red|blue|purple|slate|gray)-\d{2,3}\b/,
    )
    expect(source).not.toContain('ui/card')
    expect(source).not.toContain('ui/alert')
  })
})
