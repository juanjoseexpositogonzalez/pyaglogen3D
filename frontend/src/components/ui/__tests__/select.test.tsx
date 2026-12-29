/**
 * #498: the compact select used by the chart toolbars clipped its value.
 *
 * jsdom does not lay anything out, so these tests pin the classes that decide
 * the box: a compact select must not inherit the default `h-10`/`py-2`/`w-full`,
 * and the chevron must be centred instead of pinned to `top-3`.
 */
import { render, screen } from '@testing-library/react'
import React from 'react'
import { describe, expect, it } from 'vitest'

import { Select } from '../select'

const options = [
  { value: 'a', label: 'Top Left' },
  { value: 'b', label: 'Bottom Right' },
]

const chevronOf = (select: HTMLElement) =>
  select.parentElement?.querySelector('svg') as SVGElement

describe('<Select /> sizing (#498)', () => {
  it('keeps the default size unchanged', () => {
    render(<Select aria-label="Pick" options={options} />)
    const select = screen.getByRole('combobox', { name: 'Pick' })

    expect(select.className).toContain('h-10')
    expect(select.className).toContain('w-full')
    expect(select.className).toContain('text-sm')
  })

  it('renders a compact select that sizes to its longest option', () => {
    render(<Select aria-label="Pick" size="sm" options={options} />)
    const select = screen.getByRole('combobox', { name: 'Pick' })
    const classes = select.className.split(/\s+/)

    expect(classes).toEqual(expect.arrayContaining(['h-8', 'py-1', 'text-xs', 'w-auto']))
    expect(classes).not.toEqual(expect.arrayContaining(['h-10']))
    expect(classes).not.toContain('py-2')
    expect(classes).not.toContain('w-full')
    expect(classes).not.toContain('text-sm')
    // Every option stays selectable, the long ones included.
    expect(screen.getByRole('option', { name: 'Bottom Right' })).toBeTruthy()
  })

  it('centres the chevron vertically at every size', () => {
    for (const size of ['default', 'sm'] as const) {
      const { unmount } = render(<Select aria-label="Pick" size={size} options={options} />)
      const chevron = chevronOf(screen.getByRole('combobox', { name: 'Pick' }))
      const classes = (chevron.getAttribute('class') ?? '').split(/\s+/)

      expect(classes).toEqual(expect.arrayContaining(['top-1/2', '-translate-y-1/2']))
      expect(classes).not.toContain('top-3')
      unmount()
    }
  })
})
