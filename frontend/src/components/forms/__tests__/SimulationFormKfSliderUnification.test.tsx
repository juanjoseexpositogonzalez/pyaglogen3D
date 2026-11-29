import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { SimulationForm } from '../SimulationForm'

// ---------------------------------------------------------------------------
// #344 — with a `fixed` target_kf distribution, the slider and the box are
// one number in two controls (option A). Moving either moves both, and the
// number the request carries is the number the screen shows.
// ---------------------------------------------------------------------------

/**
 * Same shape as the seed-type suite: render, pick the algorithm, and address
 * the controls through the labels a reader actually has.
 */
function renderWithAlgorithm(algorithm: string) {
  const onSubmit = vi.fn()
  render(<SimulationForm onSubmit={onSubmit} />)

  const algorithmSelect = screen.getAllByRole('combobox')[0] as HTMLSelectElement
  fireEvent.change(algorithmSelect, { target: { value: algorithm } })

  return { onSubmit }
}

/** The native range input under the label that carries its value. */
const sliderUnder = (label: RegExp) => {
  const node = screen
    .getByText(label)
    .closest('div')?.querySelector('input[type="range"]')
  if (!node) throw new Error(`no range input under ${label}`)
  return node as HTMLInputElement
}

const setTargetKfSlider = (value: number) =>
  fireEvent.change(sliderUnder(/Target Prefactor \(kf\)/), {
    target: { value: String(value) },
  })

/**
 * The prefactor's "valor" box — the dpo selector renders the same label
 * first, so the prefactor's is the second one (same indexing the seed-type
 * suite uses for `setCarriedKf`).
 */
const kfValueBox = () => screen.getAllByLabelText('valor')[1] as HTMLInputElement

describe('SimulationForm — kf slider and fixed distribution are one number (#344)', () => {
  it('moving the slider moves the number the request carries', async () => {
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    setTargetKfSlider(1.9)

    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))

    const payload = onSubmit.mock.calls[0][0]
    // One number, both aliases: the scalar and the distribution's fixed
    // value must agree with the slider the reader moved.
    expect(payload.parameters.target_kf).toBe(1.9)
    expect(payload.parameters.target_kf_distribution).toEqual({
      mode: 'fixed',
      value: 1.9,
    })
  })

  it('moving the slider moves the box, not just the payload', () => {
    renderWithAlgorithm('tunable_cc')

    setTargetKfSlider(1.9)

    // The label a sighted reader pairs with the slider, and the box the
    // distribution renders: both must show the moved number. A payload that
    // silently diverged from both was exactly the bug (#344).
    expect(screen.getByText(/Target Prefactor \(kf\): 1\.90/)).toBeDefined()
    expect(kfValueBox().value).toBe('1.9')
  })

  it('typing in the box moves the slider the same way', async () => {
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    fireEvent.change(kfValueBox(), { target: { value: '1.7' } })

    expect(screen.getByText(/Target Prefactor \(kf\): 1\.70/)).toBeDefined()
    expect(
      (sliderUnder(/Target Prefactor \(kf\)/) as HTMLInputElement).value,
    ).toBe('1.7')

    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.target_kf).toBe(1.7)
  })

  it('the dimers gate reacts to the slider, not only to the box', () => {
    // The acceptance criterion's second half: what the gate decides must be
    // the same number the screen shows. At Df 2.7 with the default kf 1.3 the
    // gate holds the seed type at dimers; lowering the kf via the SLIDER to
    // 1.2 — where dimers misses the band too (S3) — must release the hold,
    // because that is the number the request now carries.
    renderWithAlgorithm('tunable_cc')

    fireEvent.change(sliderUnder(/Target Fractal Dimension \(Df\)/), {
      target: { value: '2.7' },
    })

    const control = screen.getByLabelText(/seed type/i) as HTMLSelectElement
    expect(control.disabled).toBe(true)

    setTargetKfSlider(1.2)

    expect(control.disabled).toBe(false)
    // At kf 1.2 dimers misses the band too (S3), so the gate holds nothing:
    // the status region carries no dimers advice at all. An empty note is
    // the expected shape — the seed-type suite asserts the same `""`.
    const note = screen.queryByRole('status')
    expect(note?.textContent ?? '').not.toMatch(/dimers/i)
  })
})
