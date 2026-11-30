/**
 * Kit-migration guard for ModelPickerSection (#401).
 *
 * The component was declared out of surface when the AI screens moved to
 * the design-system kit (#267): raw Tailwind palettes (text-yellow-400,
 * gray-*) and its own hand-rolled <select>. These tests pin the contract
 * the issue installs:
 *
 *   - no raw palette literals (hex, gray-*, yellow-*) ride the file —
 *     warnings use the kit's semantic tokens (text-warning, text-ink-*);
 *   - the model dropdown is the kit's Select (the ui/select component
 *     renders a chevron affordance the raw <select> never had);
 *   - the refresh affordance is the kit's Button (outline, icon size),
 *     not a hand-rolled border-gray button.
 *
 * The behavioral tests (what text the user sees) live in
 * ModelPickerSection.test.tsx and run unchanged against the migrated
 * component — that file is the behavior contract; this one is the
 * presentation contract.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ModelPickerSection } from '../ModelPickerSection'
import type { ModelInfo } from '@/lib/ai-api'

const MODELS: ModelInfo[] = [
  { id: 'gpt-4o', display_name: 'GPT 4o', is_recommended: true },
  { id: 'gpt-4o-mini', display_name: 'GPT 4o Mini', is_recommended: false },
]

const PROPS = {
  availableModels: MODELS,
  currentModelName: 'gpt-4o',
  modelsRefreshedAt: '2026-05-09T10:00:00Z',
  onModelChange: () => {},
  onRefreshModels: () => Promise.resolve(),
}

const SOURCE = readFileSync(
  join(process.cwd(), 'src/components/ai/ModelPickerSection.tsx'),
  'utf8'
)

describe('ModelPickerSection kit migration (#401)', () => {
  it('carries no raw palette literals', () => {
    // The strict scan, at the strength the sibling AI screens use
    // (ai/__tests__/page.test.tsx): every Tailwind color family, every
    // color-property prefix, plus function-notation and hex literals.
    // Doc comments are stripped first so prose naming a retired class
    // does not trip the guard.
    const withoutComments = SOURCE.replace(
      /\/\*[\s\S]*?\*\/|\/\/[^\n]*/g,
      ''
    )
    const rawPalette =
      /#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|\b(?:text|bg|border|ring|divide|from|to|via|outline|decoration|accent|caret|fill|stroke)-(?:gray|slate|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)(?:-\d+)?\b|\b(?:text|bg|border|ring|divide|from|to|via|outline|decoration|accent|caret|fill|stroke)-(?:white|black)\b/
    const offenders = withoutComments
      .split('\n')
      .map((line, i) => [i + 1, line] as const)
      .filter(([, line]) => rawPalette.test(line))
    expect(offenders).toEqual([])
  })

  it('sizes the dropdown to fill the row and keeps the kit affordance', () => {
    render(<ModelPickerSection {...PROPS} />)
    const combobox = screen.getByRole('combobox')
    // The kit Select renders <div class="relative"> around the control with
    // its ChevronDown affordance — the migration's distinguishing criterion
    // (JD2-A-002); in a flex row that wrapper must sit inside a flexed sizer
    // (flex-1 min-w-0) or it shrink-to-fits to the longest option label
    // (JD-A-001).
    const wrapper = combobox.parentElement
    expect(wrapper?.className).toContain('relative')
    expect(
      wrapper?.querySelector('svg.lucide-chevron-down')
    ).not.toBeNull()
    const sizer = wrapper?.parentElement
    expect(sizer?.className).toMatch(/flex-1/)
    expect(sizer?.className).toMatch(/min-w-0/)
    // And the control keeps the kit's default height — the chevron's
    // offset is tuned for h-10, so no compact override (JD-A-006).
    expect(combobox.className).not.toMatch(/h-9|h-7|h-8/)
  })

  it('names the combobox only when the host supplies the name', () => {
    // Naming is the host's decision (JD-A-003/JD2-B-001): one picker renders
    // per provider on /ai/settings, so a constant label here would duplicate
    // the accessible name. Without a host label the control stays unnamed;
    // with one, it is exactly the host's string.
    const { container } = render(<ModelPickerSection {...PROPS} />)
    const unnamed = container.querySelector('select')
    expect(unnamed?.hasAttribute('aria-label')).toBe(false)

    render(
      <ModelPickerSection {...PROPS} selectAriaLabel="Model for Groq" />
    )
    const named = screen.getAllByRole('combobox').at(-1)
    expect(named?.getAttribute('aria-label')).toBe('Model for Groq')
  })

  it('renders the refresh affordance as the kit Button (outline, icon size)', () => {
    render(<ModelPickerSection {...PROPS} />)
    const refresh = screen.getByRole('button', { name: /refresh models/i })
    // Kit Button markers a hand-rolled mimic does not carry: the outline
    // variant's border-input and hover:bg-accent, the shared focus ring,
    // and the icon size's square h-10 w-10 (JD-A-004/JD-B-003).
    expect(refresh.className).toContain('border-input')
    expect(refresh.className).toContain('hover:bg-accent')
    expect(refresh.className).toContain('focus-visible:ring-2')
    expect(refresh.className).toMatch(/\bh-10\b/)
    expect(refresh.className).toMatch(/\bw-10\b/)
    expect(refresh.className).not.toMatch(/gray|yellow/)
  })

  it('keeps the stale warning on the semantic warning token', () => {
    render(
      <ModelPickerSection
        {...PROPS}
        currentModelName="gpt-4-turbo-retired"
        availableModels={MODELS}
      />
    )
    const warning = screen.getByText(/not in latest catalog/i)
    // Word boundary: text-warning-soft (a background tint) must not
    // satisfy the ink assertion (JD-A-005).
    expect(warning.className).toMatch(/\btext-warning\b/)
    expect(warning.className).not.toMatch(/gray|yellow|soft/)
  })

  it('keeps the empty-state CTA on the semantic warning token', () => {
    render(
      <ModelPickerSection
        {...PROPS}
        availableModels={[]}
        currentModelName=""
      />
    )
    const cta = screen.getByText(/test connection to load available models/i)
    expect(cta.className).toMatch(/\btext-warning\b/)
    expect(cta.className).not.toMatch(/gray|yellow|soft/)
  })
})

// Keep vi referenced: future mocks land here; the current file renders
// the real component only.
void vi
