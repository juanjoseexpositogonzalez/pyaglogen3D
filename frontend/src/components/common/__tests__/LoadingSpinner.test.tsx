/**
 * Kit-token guard for LoadingScreen / LoadingSpinner (#402).
 *
 * The component still used `text-muted-foreground`, a wave-1 bridge
 * utility declared out of surface when the AI screens moved to the kit
 * (#267) — and it renders inside already-migrated screens, so it was one
 * of the last living bridge utilities.
 *
 * These tests pin the contract the issue installs:
 *
 *   - no `text-muted-foreground` (the bridge utility) in the file;
 *   - both consumption points (spinner ink, message ink) use the kit's
 *     semantic token for secondary text: `text-ink-muted`;
 *   - the component's API and DOM stay untouched (behavior tests of the
 *     screens that mount it keep passing unchanged).
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { LoadingScreen, LoadingSpinner } from '../LoadingSpinner'

const SOURCE = readFileSync(
  join(process.cwd(), 'src/components/common/LoadingSpinner.tsx'),
  'utf8'
)

describe('LoadingScreen kit tokens (#402)', () => {
  it('carries no bridge utilities or raw palettes', () => {
    // The strict scan, at the strength the sibling screens use: the
    // bridge utility itself, every Tailwind color family, every
    // color-property prefix, plus function-notation and hex literals.
    // Both comment forms are stripped line-by-line (block comments
    // tracked across lines), and line numbers map one-to-one onto the
    // original source, so an offender report points at the real line
    // and prose naming a retired class never trips the guard.
    function stripComments(src: string): string[] {
      const out: string[] = []
      let inBlock = false
      for (const line of src.split('\n')) {
        let cleaned = line
        if (inBlock) {
          const end = cleaned.indexOf('*/')
          if (end === -1) {
            out.push('')
            continue
          }
          cleaned = cleaned.slice(end + 2)
          inBlock = false
        }
        for (;;) {
          const start = cleaned.indexOf('/*')
          if (start === -1) break
          const end = cleaned.indexOf('*/', start)
          if (end === -1) {
            inBlock = true
            cleaned = cleaned.slice(0, start)
            break
          }
          cleaned = cleaned.slice(0, start) + cleaned.slice(end + 2)
        }
        const lineComment = cleaned.indexOf('//')
        if (lineComment !== -1) cleaned = cleaned.slice(0, lineComment)
        out.push(cleaned)
      }
      return out
    }
    const offender =
      /\btext-muted-foreground\b|#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|\b(?:text|bg|border|ring|divide|from|to|via|outline|decoration|accent|caret|fill|stroke)-(?:gray|slate|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)(?:-\d+)?\b|\b(?:text|bg|border|ring|divide|from|to|via|outline|decoration|accent|caret|fill|stroke)-(?:white|black)\b/
    const offenders = stripComments(SOURCE)
      .map((line, i) => [i + 1, line] as const)
      .filter(([, line]) => offender.test(line))
    expect(offenders).toEqual([])
  })

  it('inks the spinner with the kit secondary token', () => {
    const { container } = render(<LoadingSpinner />)
    const spinner = container.querySelector('svg')
    // An SVG element's className is an SVGAnimatedString, not a string —
    // the attribute is the string.
    const classes = spinner?.getAttribute('class') ?? ''
    expect(classes).toMatch(/\btext-ink-muted\b/)
  })

  it('inks the message with the kit secondary token', () => {
    render(<LoadingScreen message="Loading simulation..." />)
    const message = screen.getByText('Loading simulation...')
    expect(message.className).toMatch(/\btext-ink-muted\b/)
  })
})
