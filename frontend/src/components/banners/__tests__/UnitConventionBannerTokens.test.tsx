/**
 * #189 — the banner speaks in the kit's tokens, not literal blues.
 *
 * The banner is the last surface of the interface painting outside the
 * design system's palette (border-blue-200 bg-blue-50 dark:border-blue-800
 * dark:bg-blue-950/30, text-blue-600/900/...). The rest of the product
 * speaks in tokens; the Callout kit exists for exactly this shape — a
 * condition said out loud, with icon, title and a role.
 *
 * These witnesses pin the migration:
 * - no literal Tailwind blue class survives in the rendered markup;
 * - the rendered surface uses the kit's info tone (the Callout's ring/ink/bg
 *   tokens), so the banner is no longer the page's only blue block;
 * - the dismissal contract — the thing the component does well today — keeps
 *   holding after the change (pinned by the sibling suite, and once more
 *   here through the banner's own key).
 */
import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { render } from '@testing-library/react'
import React from 'react'

import { UnitConventionBanner } from '../UnitConventionBanner'

const DISMISS_KEY_PREFIX = 'dismissed-banner:unit-convention:'

describe('UnitConventionBanner speaks in kit tokens (#189)', () => {
  beforeEach(() => {
    localStorage.clear()
  })
  afterEach(() => {
    localStorage.clear()
  })

  it('renders no literal Tailwind blue class anywhere in its markup', () => {
    const { container } = render(
      <UnitConventionBanner
        simulationId="sim-1"
        schemaVersion="v1"
        userId="user-1"
      />,
    )
    // The effect flips visible after mount; assert against the painted DOM.
    // Hardened beyond the blue family (round-1 row JD-A-001, ledger
    // 32a0b28b): arbitrary-value literals (bg-[#dbeafe]) and other
    // off-system palettes (sky-, slate-) were passing green. A hand-tuned
    // literal of ANY kind now fails: only theme tokens belong here.
    const offSystem = Array.from(container.querySelectorAll<HTMLElement>('*'))
      .flatMap((el) => Array.from(el.classList))
      .filter(
        (cls) =>
          // Arbitrary-value COLOR literals only (bg-[#dbeafe], text-[rgb(37 99 235)])
          // — sizing literals like text-[12.5px] are the kit's own typography,
          // not palette escapes.
          /^[-a-z]+-\[(#|rgb|hsl)/.test(cls) ||
          // Any named palette that is not the theme's token families
          // (ink, ink-muted, ink-faint, surface, surface-soft, surface-strong,
          // line, line-strong, brand, panel, success, warning, danger, bg, text,
          // border… and the literal color scale the theme itself defines).
          /(^|[-:])(blue|sky|indigo|violet|purple|fuchsia|pink|rose|red|orange|amber|yellow|lime|green|emerald|teal|cyan|slate|gray|grey|zinc|neutral|stone)-/.test(
            cls,
          ),
      )
    expect(offSystem).toEqual([])
  })

  it('uses the kit info tone: the Callout tokens, not its own palette', () => {
    const { container } = render(
      <UnitConventionBanner
        simulationId="sim-1"
        schemaVersion="v1"
        userId="user-1"
      />,
    )
    // The info tone's surface/ink/ring tokens — the same classes the kit
    // Callout paints for every informational note.
    const allClasses = Array.from(
      container.querySelectorAll<HTMLElement>('*'),
    ).flatMap((el) => Array.from(el.classList))
    expect(allClasses).toContain('bg-surface-soft')
    expect(allClasses).toContain('border-line-strong')
    expect(allClasses).toContain('text-ink')
  })

  it('the dismissal contract keeps holding: dismiss persists per user', () => {
    localStorage.setItem(`${DISMISS_KEY_PREFIX}user-1`, 'true')
    const { container } = render(
      <UnitConventionBanner
        simulationId="sim-1"
        schemaVersion="v1"
        userId="user-1"
      />,
    )
    expect(container.querySelector('[role="note"], [role="alert"]')).toBeNull()

    // And the other user still sees it — per-user keys, unchanged by the
    // presentation migration.
    const second = render(
      <UnitConventionBanner
        simulationId="sim-1"
        schemaVersion="v1"
        userId="user-2"
      />,
    )
    expect(
      second.container.querySelector('[role="note"], [role="alert"]'),
    ).toBeTruthy()
  })
})

describe('the banner is announced to assistive tech (#189, JD-A-002)', () => {
  beforeEach(() => {
    localStorage.clear()
  })
  afterEach(() => {
    localStorage.clear()
  })

  it('mounts inside a status live region: the insertion is announced', () => {
    // The owner's decision (round-1 row JD-A-002, ledger 32a0b28b): the
    // Callout's role="note" is not a live region, and the banner mounts
    // after first paint — without a status wrapper, an assistive-tech user
    // opening a legacy simulation would never hear that the Rg values they
    // are looking at were 2× off. The wrapper restores the announcement
    // the old role="alert" provided, without faking an alert.
    const { container } = render(
      <UnitConventionBanner
        simulationId="sim-1"
        schemaVersion="v1"
        userId="user-1"
      />,
    )
    expect(container.querySelector('[role="status"]')).toBeTruthy()
    // And the note lives inside it — the kit's semantics preserved.
    expect(container.querySelector('[role="note"]')).toBeTruthy()
  })

  it('the hidden region carries no class — no visual footprint before visibility resolves', () => {
    // #429 round 2 (JD-A2-004): the component's contract says the region is
    // empty and CLASSLESS until visible; nothing pinned that half. An
    // unconditional `mb-6` would insert a 24px empty margin on every legacy
    // page and every already-dismissed banner with every test green — the
    // mutation witness only inspects child mutations. The hidden region's
    // className must stay empty (undefined renders no class attribute).
    // The dismissed user's DOM is the steady hidden state: the effect
    // resolved invisible, so this asserts the SETTLED hidden region, not a
    // pre-effect tick — stronger, because it is the state every
    // already-dismissed banner on every legacy page carries forever.
    window.localStorage.setItem(
      'dismissed-banner:unit-convention:user-1',
      'true',
    )
    const { container } = render(
      <UnitConventionBanner
        simulationId="sim-1"
        schemaVersion="v1"
        userId="user-1"
      />,
    )
    const region = container.querySelector('[role="status"]') as HTMLElement
    expect(region).toBeTruthy()
    expect(region.className).toBe('')
    // The note must not be there either — the hidden region is empty.
    expect(region.querySelector('[role="note"]')).toBeNull()
  })

  it('the status region PRE-EXISTS its text: the note arrives as a change, not an insertion', () => {
    // #429 (JD-A-005, ledger 3d93360a): a live region created together
    // with its content is generally not announced by assistive tech — the
    // component used to return null until the visibility effect resolved,
    // then mount the wrapper and its text in the SAME commit, which is
    // exactly that case. The region must commit EMPTY first and receive
    // the note afterwards, so the text's arrival is a content change in a
    // region that already existed.
    //
    // Mutation records make the commit order observable from outside:
    // React builds a fresh subtree off-DOM before attaching it, so a
    // same-commit mount leaves ONE record (the region arriving with the
    // note inside); a pre-existing region leaves TWO — the empty region's
    // insertion, then a LATER record adding the note into that same,
    // already-connected region. That second record is the announcement
    // trigger; without it there is nothing to announce.
    const container = document.createElement('div')
    document.body.appendChild(container)

    const observer = new MutationObserver(() => {})
    observer.observe(container, { childList: true, subtree: true })

    const { unmount } = render(
      <UnitConventionBanner
        simulationId="sim-1"
        schemaVersion="v1"
        userId="user-1"
      />,
      { container },
    )

    // takeRecords(): the queued mutations, before any microtask delivers
    // them — the commits as they happened, in order.
    const records = observer.takeRecords()
    observer.disconnect()

    const regionInsert = records.findIndex((record) =>
      Array.from(record.addedNodes).some(
        (node) =>
          node instanceof HTMLElement && node.getAttribute('role') === 'status',
      ),
    )
    expect(regionInsert).toBeGreaterThanOrEqual(0)

    const region = Array.from(records[regionInsert].addedNodes).find(
      (node) =>
        node instanceof HTMLElement && node.getAttribute('role') === 'status',
    ) as HTMLElement

    // The note's arrival must be a SEPARATE, LATER mutation whose target
    // is the region itself: content added to a live region that
    // pre-existed it. A same-commit mount has no such record.
    const noteArrival = records.slice(regionInsert + 1).find((record) => {
      if (record.target !== region) return false
      return Array.from(record.addedNodes).some(
        (node) =>
          node instanceof HTMLElement &&
          (node.getAttribute('role') === 'note' ||
            !!node.querySelector('[role="note"]')),
      )
    })
    expect(noteArrival).toBeTruthy()

    // And the region that pre-existed is the one that ends up carrying the
    // note (live node: it now holds the rendered Callout).
    expect(region.querySelector('[role="note"]')).toBeTruthy()

    unmount()
    container.remove()
  })
})
