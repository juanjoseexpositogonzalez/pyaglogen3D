import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('@/lib/api', () => ({
  simulationsApi: { calculateOptical: vi.fn() },
}))

import { simulationsApi } from '@/lib/api'
import { OpticalPropertiesSection } from '../OpticalPropertiesSection'

// #517 (S4): the optical-properties numeric fields can be emptied while
// typing, and an empty or out-of-range field blocks the calculation with a
// message next to it instead of silently putting a default back.

const calculate = vi.mocked(simulationsApi.calculateOptical)

beforeEach(() => {
  calculate.mockReset()
  calculate.mockResolvedValue({
    method: 'tmatrix',
    wavelength: 550,
    refractive_index: { n: 1.95, k: 0.79 },
    c_ext: 1,
    c_sca: 1,
    c_abs: 1,
    q_ext: 1,
    q_sca: 1,
    q_abs: 1,
    asymmetry_g: 0.5,
    single_scatter_albedo: 0.5,
  } as never)
})

function renderSection() {
  render(<OpticalPropertiesSection projectId="p-1" simulationId="s-1" />)
}

const run = () => fireEvent.click(screen.getByRole('button', { name: /calculate/i }))

// [input id, request key, a valid value, an out-of-range value]
const FIELDS: Array<[string, string, string, string]> = [
  ['wavelength', 'wavelength', '200', '50'],
  ['medium', 'medium_index', '1.5', '5'],
  ['refractiveN', 'refractive_index_n', '2', '9'],
  ['refractiveK', 'refractive_index_k', '0', '9'],
]

describe.each(FIELDS)('OpticalPropertiesSection — %s (#517 S4)', (id, key, valid, outOfRange) => {
  const input = () => document.getElementById(id) as HTMLInputElement
  const message = () => document.getElementById(`${id}-error`)

  it('can be emptied and then take a new number', async () => {
    renderSection()
    fireEvent.change(input(), { target: { value: '' } })
    expect(input().value).toBe('')
    fireEvent.change(input(), { target: { value: valid } })
    expect(input().value).toBe(valid)

    run()
    await waitFor(() => expect(calculate).toHaveBeenCalledTimes(1))
    expect((calculate.mock.calls[0][2] as unknown as Record<string, unknown>)[key]).toBe(Number(valid))
  })

  it('blocks the calculation while empty, with a message next to the field', () => {
    renderSection()
    fireEvent.change(input(), { target: { value: '' } })
    run()

    expect(calculate).not.toHaveBeenCalled()
    expect(message()?.textContent).toMatch(/required/i)
  })

  it('blocks the calculation when out of range', () => {
    renderSection()
    fireEvent.change(input(), { target: { value: outOfRange } })
    run()

    expect(calculate).not.toHaveBeenCalled()
    expect(input().value).toBe(outOfRange)
    expect(message()?.textContent).toMatch(/between/i)
  })
})

describe('OpticalPropertiesSection — dipoles per wavelength (#517 S4)', () => {
  it('can be emptied and blocks the DDA calculation while empty', async () => {
    renderSection()
    fireEvent.click(screen.getByRole('button', { name: /dda/i }))
    const dipoles = document.getElementById('dipoles') as HTMLInputElement
    fireEvent.change(dipoles, { target: { value: '' } })
    expect(dipoles.value).toBe('')
    run()
    expect(calculate).not.toHaveBeenCalled()
    expect(document.getElementById('dipoles-error')?.textContent).toMatch(/required/i)

    fireEvent.change(dipoles, { target: { value: '20' } })
    run()
    await waitFor(() => expect(calculate).toHaveBeenCalledTimes(1))
    expect(calculate.mock.calls[0][2].dipoles_per_wavelength).toBe(20)
  })

  it('a preset discards a stale draft even when it sets the number the draft was typed against', () => {
    renderSection()
    const n = document.getElementById('refractiveN') as HTMLInputElement
    fireEvent.change(n, { target: { value: '9' } })
    expect(n.value).toBe('9')

    fireEvent.click(screen.getByRole('button', { name: /soot/i }))

    expect(n.value).toBe('1.95')
  })

  it('a preset still sets the refractive index boxes', () => {
    renderSection()
    fireEvent.click(screen.getByRole('button', { name: /water/i }))
    expect((document.getElementById('refractiveN') as HTMLInputElement).value).toBe('1.33')
  })
})
