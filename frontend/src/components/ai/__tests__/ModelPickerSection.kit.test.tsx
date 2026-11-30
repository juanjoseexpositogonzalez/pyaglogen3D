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
    // The strict scan the issue names: no hex colors, no gray-*/yellow-*
    // palette utilities. Semantic tokens (ink, warning) and structural
    // utilities (borders from the theme, spacing) are what remain.
    const rawPalette = /#[0-9a-fA-F]{3,8}\b|\b(?:text|bg|border)-(?:gray|yellow)-\d+/
    const offenders = SOURCE.split('\n').map((line, i) => [i + 1, line] as const)
      .filter(([, line]) => rawPalette.test(line))
    expect(offenders).toEqual([])
  })

  it('renders the kit Select chevron affordance for the model dropdown', () => {
    render(<ModelPickerSection {...PROPS} />)
    // The ui/select component renders a ChevronDown icon next to the
    // combobox; the old hand-rolled <select> had none.
    const combobox = screen.getByRole('combobox')
    const wrapper = combobox.closest('div.relative')
    expect(wrapper).not.toBeNull()
    expect(wrapper?.querySelector('svg.lucide-chevron-down')).not.toBeNull()
  })

  it('renders the refresh affordance as the kit Button (outline, icon size)', () => {
    render(<ModelPickerSection {...PROPS} />)
    const refresh = screen.getByRole('button', { name: /refresh models/i })
    // The kit Button (outline variant, square icon size — compact h-9 to
    // match the row's Select height) replaces the old hand-rolled
    // border-gray padded box.
    expect(refresh.className).toContain('h-9')
    expect(refresh.className).toContain('w-9')
    expect(refresh.className).toContain('border')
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
    expect(warning.className).toContain('text-warning')
    expect(warning.className).not.toMatch(/yellow|gray/)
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
    expect(cta.className).toContain('text-warning')
    expect(cta.className).not.toMatch(/yellow|gray/)
  })
})

// Keep vi referenced: future mocks land here; the current file renders
// the real component only.
void vi
