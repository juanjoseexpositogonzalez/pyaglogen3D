/**
 * AI assistant migrated onto the design-system kit (issue #183, slice 2).
 *
 * Asserted through what a reader can perceive — headings, roles, messages,
 * empty states — plus two things the page has to keep regardless of how it is
 * built: it draws no navigation or page frame of its own, and it carries no
 * colour literal. A test that only counted imports would pass a refactor that
 * breaks the page.
 *
 * Plain matchers only: this repository's vitest setup does not load
 * @testing-library/jest-dom.
 */
import { act, fireEvent, render as rtlRender, screen, waitFor } from '@testing-library/react'
import React from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { mockPush, mockUseAuth, mockProjectsList, mockAiApi, mockRefreshUser } = vi.hoisted(() => ({
  mockPush: vi.fn(),
  mockUseAuth: vi.fn(),
  mockProjectsList: vi.fn(),
  mockRefreshUser: vi.fn(),
  mockAiApi: {
    checkAccess: vi.fn(),
    listProviders: vi.fn(),
    getActiveConversation: vi.fn(),
    listConversations: vi.fn(),
    listNotifications: vi.fn(),
    getUnreadCount: vi.fn(),
    getRecentSimulations: vi.fn(),
    chat: vi.fn(),
    addMessage: vi.fn(),
    clearConversation: vi.fn(),
    createConversation: vi.fn(),
    setActiveConversation: vi.fn(),
    getConversation: vi.fn(),
    deleteConversation: vi.fn(),
    markAllNotificationsRead: vi.fn(),
  },
}))

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: mockPush, replace: vi.fn() }),
}))

vi.mock('next/link', () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) =>
    React.createElement('a', { href }, children),
}))

vi.mock('@/contexts/AuthContext', () => ({
  useAuth: () => mockUseAuth(),
}))

vi.mock('@/lib/ai-api', () => ({
  aiApi: mockAiApi,
}))

vi.mock('@/lib/api', () => ({
  projectsApi: { list: () => mockProjectsList() },
}))

import AIAssistantPage from '../page'

/*
  #405: the page's recent-simulations list is a react-query query now, so
  every render needs a client. A local `render` wraps the RTL one with a
  fresh QueryClient per call — isolated caches per test, no retries —
  keeping all thirteen call sites below unchanged.
*/
function render(ui: React.ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return rtlRender(
    <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>,
  )
}

// jsdom has no layout, so the transcript's auto-scroll would throw.
window.HTMLElement.prototype.scrollIntoView = vi.fn()

const provider = () => ({
  id: 'p1',
  provider: 'anthropic' as const,
  model_name: 'claude-sonnet-4-20250514',
  is_default: true,
  is_active: true,
  available_models: [],
  models_refreshed_at: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
})

const conversation = (overrides: Record<string, unknown> = {}) => ({
  id: 'c1',
  title: 'New Conversation',
  project: null,
  is_active: true,
  message_count: 0,
  messages: [],
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  ...overrides,
})

const storedMessage = (overrides: Record<string, unknown> = {}) => ({
  id: 'm1',
  role: 'user',
  content: 'Hello there',
  tool_calls: [],
  token_usage: {},
  created_at: '2026-01-01T00:00:00Z',
  ...overrides,
})

const notification = (overrides: Record<string, unknown> = {}) => ({
  id: 'n1',
  notification_type: 'simulation_complete',
  notification_type_display: 'Simulation complete',
  title: 'Run finished',
  message: 'Your simulation finished',
  data: {},
  is_read: false,
  created_at: '2026-01-01T00:00:00Z',
  ...overrides,
})

const simulation = (overrides: Record<string, unknown> = {}) => ({
  id: 's1',
  name: 'Run one',
  algorithm: 'dla',
  status: 'completed',
  n_particles: 1000,
  project_id: 'proj-1',
  project_name: 'Agglomerates',
  created_at: '2026-01-01T00:00:00Z',
  completed_at: '2026-01-01T00:05:00Z',
  metrics: { fractal_dimension: 2.5, radius_of_gyration: 1.234 },
  ...overrides,
})

const sourceOf = async () => {
  const { readFileSync } = await import('node:fs')
  const { join } = await import('node:path')
  return readFileSync(join(process.cwd(), 'src/app/ai/page.tsx'), 'utf8')
}

const titleAppears = () =>
  screen.findByRole('heading', { level: 1, name: /ai assistant/i })

describe('AI Assistant', () => {
  beforeEach(() => {
    mockUseAuth.mockReturnValue({
      user: { id: 'u1', email: 'ada@example.com' },
      isLoading: false,
    })
    mockAiApi.checkAccess.mockResolvedValue({ has_access: true, reason: 'staff' })
    mockAiApi.listProviders.mockResolvedValue({ results: [provider()] })
    mockProjectsList.mockResolvedValue({
      results: [{ id: 'proj-1', name: 'Agglomerates' }],
    })
    mockAiApi.getActiveConversation.mockResolvedValue(conversation())
    mockAiApi.listConversations.mockResolvedValue({ results: [conversation()] })
    mockAiApi.listNotifications.mockResolvedValue({ results: [] })
    mockAiApi.getUnreadCount.mockResolvedValue({ count: 0 })
    mockAiApi.getRecentSimulations.mockResolvedValue({ simulations: [] })
    mockAiApi.chat.mockResolvedValue({
      message: 'Hi from the model',
      tool_calls: [],
      usage: { input_tokens: 1, output_tokens: 1 },
    })
    mockAiApi.addMessage.mockResolvedValue({})
    mockAiApi.markAllNotificationsRead.mockResolvedValue({ message: 'ok' })
  })

  /*
    #419: vitest runs a file's own afterEach (this mock clear) before the
    setup's global RTL cleanup, so under load a late flush from the previous
    test's mount chain could record a call AFTER the count was cleared and
    the next test would see it. Clearing in beforeEach instead resets history
    only after the previous test's teardown has flushed. The assertion below
    is unchanged: a gate regression still fires the fetch from this test's
    own render and must fail here.
  */
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('draws no navigation of its own: the shell owns the only one', async () => {
    const { container } = render(<AIAssistantPage />)
    await titleAppears()

    // Not "renders no <header>": the kit's own PageHeader is a <header>, so that
    // assertion would fail for the wrong reason. A <nav> is what a screen
    // growing its own navigation looks like, and the shell draws the only one
    // this route gets. Asserted after the screen has loaded, so the loading
    // branch cannot satisfy it.
    expect(container.querySelector('nav')).toBeNull()
  })

  it('sends a session-less visitor to the sign-in screen, because the shell leaves this route chromeless', async () => {
    // `/ai` is not in `middleware.ts`'s protectedRoutes, and the shell paints no
    // rail and no top bar without a session, so the redirect in this page's
    // effect is the only way out of the screen. Nothing else pins it: with the
    // effect deleted, every other test here stays green.
    mockUseAuth.mockReturnValue({ user: null, isLoading: false })
    render(<AIAssistantPage />)

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith('/auth/login'))
  })

  it('draws no page frame of its own: the shell owns the gutter and the padding', async () => {
    const { container } = render(<AIAssistantPage />)
    await titleAppears()
    const source = await sourceOf()

    // `/ai` is not chromeless (AppShell.isChromeless is `/` and `/auth/*`
    // only), so the shell already wraps this route in a padded, max-width
    // column. A `<main>` of the screen's own stacked a second landmark on top
    // of the shell's.
    expect(container.querySelector('main')).toBeNull()
    expect(source).not.toMatch(/\bcontainer\b/)
  })

  it('titles the page once, at level 1', async () => {
    render(<AIAssistantPage />)

    expect(await titleAppears()).toBeTruthy()
  })

  it('stops the mount chain when the page unmounts before access resolves (#419)', async () => {
    // #419 round 2 (JD-A-003): the cancellation guard had no test, which is
    // how a by-value flag shipped as dead code. The discriminating scenario:
    // unmount before checkAccess resolves, then let it resolve — the chain
    // must not run loadData (no providers/projects fetch) after the boundary.
    let resolveAccess: (v: { has_access: boolean; reason: string }) => void = () => {}
    mockAiApi.checkAccess.mockImplementation(
      () => new Promise((r) => { resolveAccess = r }),
    )
    const { unmount } = render(<AIAssistantPage />)
    // Wiring, not negatives alone (round 2, JD-A2-001): if the mount effect
    // ever stops calling checkAccess, the resolver stays its no-op default,
    // the promise never settles, and both negatives below pass vacuously.
    expect(mockAiApi.checkAccess).toHaveBeenCalledTimes(1)
    unmount()
    await act(async () => {
      resolveAccess({ has_access: true, reason: 'staff' })
    })
    expect(mockAiApi.listProviders).not.toHaveBeenCalled()
    expect(mockProjectsList).not.toHaveBeenCalled()
  })

  it('gates the assistant behind the access check, without loading data', async () => {
    mockAiApi.checkAccess.mockResolvedValue({
      has_access: false,
      reason: 'not_granted',
    })
    render(<AIAssistantPage />)

    expect(
      await screen.findByRole('heading', { level: 2, name: /access required/i }),
    ).toBeTruthy()
    expect(screen.getByText(/not enabled for your account/i)).toBeTruthy()
    expect(
      screen.getByRole('button', { name: /back to dashboard/i }),
    ).toBeTruthy()
    expect(mockAiApi.listProviders).not.toHaveBeenCalled()
    // #405 (JD-A-003 of ledger 7be8dcc6): the recent-simulations query is
    // gated by the same access check — without this witness a regression
    // passing enabled: true would fetch (and fail) on every refused visit.
    expect(mockAiApi.getRecentSimulations).not.toHaveBeenCalled()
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
    render(<AIAssistantPage />)

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toMatch(
      /could not be reached|answered with an error/i,
    )
    expect(
      screen.queryByRole('heading', { level: 2, name: /access required/i }),
    ).toBeNull()
    // #428 round 2 (JD-B-004): the misleading sentence the issue quotes is
    // absent too, not just the heading — a reword keeping the heading must
    // still fail here.
    expect(screen.queryByText(/contact an administrator/i)).toBeNull()
    // #428 round 2 (JD-A-001): the #162 expulsion suppression is pinned, not
    // assumed — deleting `!sessionFailed` from the guard is the mutation this
    // catches (the dashboard's witness asserts the same).
    expect(mockPush).not.toHaveBeenCalledWith('/auth/login')
    fireEvent.click(screen.getByRole('button', { name: /try again/i }))
    expect(mockRefreshUser).toHaveBeenCalledTimes(1)
  })

  it('a retry that reveals a dead session holds the redirecting screen, not the entitlement dead end (#428)', async () => {
    // #428 round 3 (JD-A2-001/JD-B2-001 of the re-judgment): refreshUser can
    // resolve having CLEARED the session (the refresh token was refused;
    // the api layer wiped the credentials and the context dropped
    // sessionFailed). The retry then re-runs the access gate with the
    // session gone — its unauthenticated call 401s and settles
    // hasAccess:false — but the page must never paint the "Access
    // Required / contact an administrator" refusal on the way to the
    // sign-in screen the guard is already navigating to. The `!user`
    // branch holds the redirecting screen instead.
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
    render(<AIAssistantPage />)

    fireEvent.click(await screen.findByRole('button', { name: /try again/i }))
    // The retry settled with the session dead: the guard's push fired...
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith('/auth/login'))
    // ...and the redirecting screen did (the positive half, JD-A3-001:
    // a regression that blanked it passed the absence checks alone).
    expect(screen.getByText(/redirecting to login/i)).toBeTruthy()
    expect(
      screen.queryByRole('heading', { level: 2, name: /access required/i }),
    ).toBeNull()
    expect(screen.queryByText(/contact an administrator/i)).toBeNull()
  })

  it('disables the retry while it is in flight — a double-click cannot race the restore (#428)', async () => {
    // #428 round 2 (JD-B-001/JD-A-004): single-use refresh tokens
    // (ROTATE_REFRESH_TOKENS + BLACKLIST_AFTER_ROTATION) make a second
    // concurrent refresh arrive with the already-rotated token and expel a
    // session that was recovering. The button must go disabled (and say so)
    // for the whole retry.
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
    render(<AIAssistantPage />)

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
    // #428 round 3 (JD-A2-002): the flag resets after the run — a retry that
    // failed again must leave the page's only control usable, not a
    // permanently disabled Retrying that only a reload can escape (deleting
    // the finally reset left every test green before this).
    const again = screen.getByRole('button', { name: /try again/i }) as HTMLButtonElement
    expect(again.disabled).toBe(false)
  })

  it('recovers the assistant after a successful retry re-runs the gate (#428)', async () => {
    // Wiring, not just the call: a retry that only called refreshUser would
    // strand the page on the failure callout with the access check's stale
    // answer. The auth double flips to a restored session once refreshUser
    // resolves, so a full recovery is observable: the gate re-runs and the
    // assistant loads.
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
    // #428 round 2 (JD-A-002): the access check is session-sensitive — it
    // rejects during the failed round and resolves only after the retry
    // restored the session. With a mount-round `has_access: true` the old
    // witness could not tell a gate re-run from a bare `setIsLoading(false)`;
    // now the recovery requires checkAccess to be called twice and to fail
    // the first time.
    mockAiApi.checkAccess.mockImplementation(async () => {
      if (!restored) throw new Error('Service unavailable')
      return { has_access: true, reason: 'staff' }
    })
    render(<AIAssistantPage />)

    fireEvent.click(await screen.findByRole('button', { name: /try again/i }))
    expect(await titleAppears()).toBeTruthy()
    expect(mockAiApi.checkAccess).toHaveBeenCalledTimes(2)
  })

  it('asks for a provider through the empty state when none is configured', async () => {
    mockAiApi.listProviders.mockResolvedValue({ results: [] })
    render(<AIAssistantPage />)

    expect(
      await screen.findByRole('heading', {
        level: 2,
        name: /configure ai provider/i,
      }),
    ).toBeTruthy()
    const link = screen.getByRole('link', {
      name: /go to settings/i,
    }) as HTMLAnchorElement
    expect(link.getAttribute('href')).toBe('/ai/settings')
  })

  it('renders the stored conversation as speaker-labelled turns', async () => {
    mockAiApi.getActiveConversation.mockResolvedValue(
      conversation({
        messages: [
          storedMessage({ id: 'm1', role: 'user', content: 'Which algorithms exist?' }),
          storedMessage({
            id: 'm2',
            role: 'assistant',
            content: 'DLA and DLCA.',
            tool_calls: [],
          }),
        ],
        message_count: 2,
      }),
    )
    render(<AIAssistantPage />)

    expect(await screen.findByText('Which algorithms exist?')).toBeTruthy()
    expect(screen.getByText('DLA and DLCA.')).toBeTruthy()
    expect(screen.getAllByText('You').length).toBeGreaterThan(0)
    expect(screen.getAllByText('AI Assistant').length).toBeGreaterThan(0)
  })

  it('sends the composed history and appends the assistant reply', async () => {
    render(<AIAssistantPage />)

    const input = (await screen.findByLabelText('Message')) as HTMLTextAreaElement
    fireEvent.change(input, { target: { value: 'Run a DLA simulation' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))

    await waitFor(() =>
      expect(mockAiApi.chat).toHaveBeenCalledWith(
        [{ role: 'user', content: 'Run a DLA simulation' }],
        undefined,
      ),
    )
    expect(await screen.findByText('Hi from the model')).toBeTruthy()
  })

  it('passes the selected project as the chat context', async () => {
    render(<AIAssistantPage />)

    const select = (await screen.findByLabelText(
      'Project context',
    )) as HTMLSelectElement
    fireEvent.change(select, { target: { value: 'proj-1' } })
    const input = screen.getByLabelText('Message') as HTMLTextAreaElement
    fireEvent.change(input, { target: { value: 'Hello' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))

    await waitFor(() =>
      expect(mockAiApi.chat).toHaveBeenCalledWith(
        [{ role: 'user', content: 'Hello' }],
        'proj-1',
      ),
    )
  })

  it('announces a chat failure and restores the input', async () => {
    mockAiApi.chat.mockRejectedValue(new Error('Model unavailable'))
    render(<AIAssistantPage />)

    const input = (await screen.findByLabelText('Message')) as HTMLTextAreaElement
    fireEvent.change(input, { target: { value: 'Hello' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Model unavailable')
    await waitFor(() => expect(input.value).toBe('Hello'))
  })

  it('shows a simulation state as a worded chip and Rg as the engine value', async () => {
    mockAiApi.getRecentSimulations.mockResolvedValue({
      simulations: [simulation()],
    })
    render(<AIAssistantPage />)

    // State is never colour alone: the chip always carries its word.
    expect(await screen.findByText('Completed')).toBeTruthy()
    // Df and Rg go through `Num`, which keeps the unit a sibling; with no
    // parameters exposed, Rg stays the dimensionless engine value.
    expect(screen.getByText('2.50')).toBeTruthy()
    expect(screen.getByText('1.23')).toBeTruthy()
    expect(screen.getByText('(engine)')).toBeTruthy()
  })

  it('scales Rg to nm when the backend exposes the particle diameter', async () => {
    mockAiApi.getRecentSimulations.mockResolvedValue({
      simulations: [
        simulation({ parameters: { primary_particle_diameter_nm: 100 } }),
      ],
    })
    render(<AIAssistantPage />)

    // 1.234 engine units × (100 / 2) nm = 61.7 nm.
    expect(await screen.findByText('61.7')).toBeTruthy()
    expect(screen.getByText('nm')).toBeTruthy()
    expect(screen.queryByText('(engine)')).toBeNull()
  })

  it('marks all notifications read through the API', async () => {
    mockAiApi.listNotifications.mockResolvedValue({
      results: [notification()],
    })
    mockAiApi.getUnreadCount.mockResolvedValue({ count: 3 })
    render(<AIAssistantPage />)

    fireEvent.click(await screen.findByRole('button', { name: /notifications/i }))
    fireEvent.click(screen.getByRole('button', { name: /mark all read/i }))

    await waitFor(() =>
      expect(mockAiApi.markAllNotificationsRead).toHaveBeenCalled(),
    )
  })

  it('carries no colour literal and no card bridge', async () => {
    const source = await sourceOf()

    expect(source).not.toMatch(/#(?=[0-9a-fA-F]*[a-fA-F])[0-9a-fA-F]{3,8}\b/)
    expect(source).not.toMatch(/rgba?\(/)
    // The raw Tailwind palettes (`bg-gray-800`, `text-green-400`) are not
    // tokens: they survived the old theme and would survive the next one.
    expect(source).not.toMatch(
      /\b(?:bg|text|border)-(?:yellow|green|red|blue|purple|slate|gray)-\d{2,3}\b/,
    )
    expect(source).not.toContain('ui/card')
  })
})
