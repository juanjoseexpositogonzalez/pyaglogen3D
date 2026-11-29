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

/**
 * The prefactor's mode select — the dropdown that opens the distribution
 * (`normal`/`uniform`) or closes it back to `fixed`.
 */
const kfModeSelect = () =>
  screen.getByLabelText('target_kf: modo de distribución') as HTMLSelectElement

const openKfDistribution = () =>
  fireEvent.change(kfModeSelect(), { target: { value: 'normal' } })

const closeKfDistribution = () =>
  fireEvent.change(kfModeSelect(), { target: { value: 'fixed' } })

describe('SimulationForm — the unification stops at the mode boundary (#344 JD round 1)', () => {
  it('dragging the slider with an open distribution does not collapse it (JD-A-001)', async () => {
    // The `fixed` guard is the only thing standing between the slider and
    // the reader's typed μ/σ: deleting it would rewrite {mode:'normal'} to
    // {mode:'fixed', value}, silently discarding both, and the request
    // would change shape. This witness is what makes that deletion fail CI.
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    openKfDistribution()
    setTargetKfSlider(1.9)

    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.target_kf_distribution.mode).toBe('normal')
    // Inherited from the fixed 1.3 by the mode change, not touched by the
    // drag: mean 1.3, std 10% of it — exactly what DistributionSelector
    // builds when the reader opens the distribution.
    expect(payload.parameters.target_kf_distribution).toEqual({
      mode: 'normal',
      mean: 1.3,
      std: 0.13,
    })
  })

  it('with an open distribution the slider keeps its legacy role: the scalar only (JD-B-003)', () => {
    // The comment on the slider documents the open-mode role; this pins it.
    // The scalar moves (it is the payload's legacy alias, which the worker
    // ignores while the distribution expands), the label follows the
    // scalar, and the distribution keeps its own numbers.
    renderWithAlgorithm('tunable_cc')

    openKfDistribution()
    setTargetKfSlider(1.9)

    expect(screen.getByText(/Target Prefactor \(kf\): 1\.90/)).toBeDefined()
    expect(kfModeSelect().value).toBe('normal')
  })

  it('typing in the box also syncs the scalar, so opening the distribution keeps the number (JD-A-002)', async () => {
    // The sync is bidirectional or it is not a shared number: typing 1.7 in
    // the box and then opening the distribution must leave the label (which
    // reads the scalar in open modes) at 1.70, not jump back to a stale 1.30,
    // and the distribution's mean inherits the same number.
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    fireEvent.change(kfValueBox(), { target: { value: '1.7' } })
    openKfDistribution()

    expect(screen.getByText(/Target Prefactor \(kf\): 1\.70/)).toBeDefined()

    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.target_kf).toBe(1.7)
    expect(payload.parameters.target_kf_distribution).toEqual({
      mode: 'normal',
      mean: 1.7,
      std: 0.17,
    })
  })

  it('the mode round-trip hands the number back and forth (JD-B-003)', () => {
    // fixed 1.7 → normal (mean 1.7) → fixed (value 1.7): the number the
    // reader chose survives the round trip and ends up driving the slider,
    // the box and the label — the same number, still two controls.
    renderWithAlgorithm('tunable_cc')

    fireEvent.change(kfValueBox(), { target: { value: '1.7' } })
    openKfDistribution()
    closeKfDistribution()

    expect(kfValueBox().value).toBe('1.7')
    expect(sliderUnder(/Target Prefactor \(kf\)/).value).toBe('1.7')
    expect(screen.getByText(/Target Prefactor \(kf\): 1\.70/)).toBeDefined()
  })

  it('an empty box keeps the display fallback and refuses the submit (JD-A-003, #243)', () => {
    // The one state where the shared number has no value: the box is empty
    // (null), the submit is refused before any payload exists, and the
    // label and thumb fall back to the stored scalar — the last number the
    // reader had. Pinning it keeps a future refactor from turning the
    // fallback into a crash or a phantom number.
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    setTargetKfSlider(1.9)
    fireEvent.change(kfValueBox(), { target: { value: '' } })

    expect(screen.getByText(/Target Prefactor \(kf\): 1\.90/)).toBeDefined()
    expect(sliderUnder(/Target Prefactor \(kf\)/).value).toBe('1.9')

    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))
    expect(onSubmit).not.toHaveBeenCalled()
  })
})
