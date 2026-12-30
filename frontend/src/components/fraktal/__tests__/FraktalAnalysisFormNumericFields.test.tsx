import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { FraktalAnalysisForm } from '../FraktalAnalysisForm'

// #517 (S4): the FRAKTAL form's numeric fields follow the same rule as the
// simulation form — they can be emptied while typing, and an empty or
// out-of-range field blocks the submit with a message next to it.

const SIMULATIONS = [
  {
    id: 'sim-1',
    algorithm: 'tunable_cc',
    status: 'completed',
    created_at: '2026-10-02T10:00:00Z',
  },
] as const

function renderOnProjection() {
  const onSubmit = vi.fn()
  render(
    // SAFETY: the fixture carries only the fields the form reads.
    <FraktalAnalysisForm onSubmit={onSubmit} simulations={SIMULATIONS as never} />,
  )
  fireEvent.change(screen.getByRole('combobox', { name: 'Image source' }), {
    target: { value: 'simulation_projection' },
  })
  fireEvent.change(screen.getByRole('combobox', { name: 'Select Simulation' }), {
    target: { value: 'sim-1' },
  })
  return { onSubmit }
}

const submit = () => fireEvent.click(screen.getByRole('button', { name: 'Run FRAKTAL Analysis' }))

// [input id, payload reader, a valid value, an out-of-range value]
type Reader = (p: Record<string, unknown>) => unknown
const FIELDS: Array<[string, Reader, string, string]> = [
  ['resolution', (p) => (p.projection_params as Record<string, unknown>).resolution, '1024', '50'],
  ['npix', (p) => p.npix, '200', '5000'],
  ['dpo', (p) => p.dpo, '200', '5000'],
  ['escala', (p) => p.escala, '200', '5'],
  ['npo_limit', (p) => p.npo_limit, '200', '5000'],
  ['pixel_min', (p) => p.pixel_min, '200', '300'],
  ['pixel_max', (p) => p.pixel_max, '250', '300'],
]

describe.each(FIELDS)('FraktalAnalysisForm — %s (#517 S4)', (id, read, valid, outOfRange) => {
  const input = () => document.getElementById(id) as HTMLInputElement
  const message = () => document.getElementById(`${id}-error`)

  it('can be emptied and then take a new number', async () => {
    const { onSubmit } = renderOnProjection()
    fireEvent.change(input(), { target: { value: '' } })
    expect(input().value).toBe('')
    fireEvent.change(input(), { target: { value: valid } })
    expect(input().value).toBe(valid)

    submit()
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(read(onSubmit.mock.calls[0][0])).toBe(Number(valid))
  })

  it('blocks the submit while empty, with a message next to the field', () => {
    const { onSubmit } = renderOnProjection()
    fireEvent.change(input(), { target: { value: '' } })
    submit()

    expect(onSubmit).not.toHaveBeenCalled()
    expect(message()?.textContent).toMatch(/required/i)
  })

  it('blocks the submit when out of range', () => {
    const { onSubmit } = renderOnProjection()
    fireEvent.change(input(), { target: { value: outOfRange } })
    submit()

    expect(onSubmit).not.toHaveBeenCalled()
    expect(input().value).toBe(outOfRange)
    expect(message()?.textContent).toMatch(/between/i)
  })
})

describe('FraktalAnalysisForm — the scale-bar helper (#517 S4)', () => {
  it('keeps a typed 0 as 0 instead of replacing it', async () => {
    // `parseInt('0') || 10` used to turn a deliberate 0 into 10.
    const { onSubmit } = renderOnProjection()
    fireEvent.change(document.getElementById('pixel_min')!, { target: { value: '0' } })
    submit()
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0].pixel_min).toBe(0)
  })

  it('can empty the scale-bar boxes, blocks while empty, and still computes npix', async () => {
    const { onSubmit } = renderOnProjection()
    const pixels = document.getElementById('scaleBarPixels') as HTMLInputElement
    fireEvent.change(pixels, { target: { value: '' } })
    expect(pixels.value).toBe('')
    submit()
    expect(onSubmit).not.toHaveBeenCalled()
    expect(document.getElementById('scaleBarPixels-error')?.textContent).toMatch(/required/i)

    fireEvent.change(pixels, { target: { value: '200' } })
    submit()
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    // 200 px for the default 100 nm bar.
    expect(onSubmit.mock.calls[0][0].npix).toBe(200)
  })
})
