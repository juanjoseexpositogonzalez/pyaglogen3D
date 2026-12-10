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
})
