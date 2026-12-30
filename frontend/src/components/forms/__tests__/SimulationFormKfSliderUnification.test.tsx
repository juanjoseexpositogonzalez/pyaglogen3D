import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { SimulationForm } from '../SimulationForm'

// ---------------------------------------------------------------------------
// #344 made the kf slider and the `fixed` distribution box one number in two
// controls. #517 (S3) removed the slider: the box is now the only control, so
// what #344 protected — the number the request carries is the number the
// screen shows — is pinned here against the box alone.
// ---------------------------------------------------------------------------

function renderWithAlgorithm(algorithm: string) {
  const onSubmit = vi.fn()
  render(<SimulationForm onSubmit={onSubmit} />)

  const algorithmSelect = screen.getAllByRole('combobox')[0] as HTMLSelectElement
  fireEvent.change(algorithmSelect, { target: { value: algorithm } })

  return { onSubmit }
}

/** The selector block under a distribution label (`target_df` / `target_kf`). */
const selector = (label: 'target_df' | 'target_kf') => {
  const node = screen.getByText(label, { selector: 'label' }).parentElement
  if (!node) throw new Error(`no selector for ${label}`)
  return within(node)
}

const kfValueBox = () => selector('target_kf').getByLabelText('valor') as HTMLInputElement

const kfModeSelect = () =>
  screen.getByLabelText('target_kf: modo de distribución') as HTMLSelectElement

const openKfDistribution = () =>
  fireEvent.change(kfModeSelect(), { target: { value: 'normal' } })

const closeKfDistribution = () =>
  fireEvent.change(kfModeSelect(), { target: { value: 'fixed' } })

describe('SimulationForm — the kf box is the one control for kf (#344, #517)', () => {
  it('typing in the box moves the number the request carries', async () => {
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    fireEvent.change(kfValueBox(), { target: { value: '1.7' } })

    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.target_kf).toBe(1.7)
    expect(payload.parameters.target_kf_distribution).toEqual({ mode: 'fixed', value: 1.7 })
  })

  it('the dimers gate reacts to the box', () => {
    // At Df 2.7 with the default kf 1.3 the gate holds the seed type at dimers;
    // lowering kf to 1.2 — where dimers misses the band too — releases it.
    renderWithAlgorithm('tunable_cc')
    fireEvent.change(selector('target_df').getByLabelText('valor'), {
      target: { value: '2.7' },
    })

    const control = screen.getByLabelText(/seed type/i) as HTMLSelectElement
    expect(control.disabled).toBe(true)

    fireEvent.change(kfValueBox(), { target: { value: '1.2' } })

    expect(control.disabled).toBe(false)
    const note = screen.queryByRole('status')
    expect(note?.textContent ?? '').not.toMatch(/dimers/i)
  })

  it('opening the distribution keeps the typed number (JD-A-002)', async () => {
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    fireEvent.change(kfValueBox(), { target: { value: '1.7' } })
    openKfDistribution()

    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.target_kf_distribution).toEqual({
      mode: 'normal',
      mean: 1.7,
      std: 0.17,
    })
    // #517: the scalar is the distribution's centre — the normal mean.
    expect(payload.parameters.target_kf).toBe(1.7)
  })

  it('the mode round-trip hands the number back (JD-B-003)', () => {
    renderWithAlgorithm('tunable_cc')

    fireEvent.change(kfValueBox(), { target: { value: '1.7' } })
    openKfDistribution()
    closeKfDistribution()

    expect(kfValueBox().value).toBe('1.7')
  })

  it('an empty box refuses the submit (JD-A-003, #243)', () => {
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    fireEvent.change(kfValueBox(), { target: { value: '' } })

    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('a kf typed for tunable_cc carries into another algorithm', () => {
    // The scalar the other algorithms' sliders read follows a deterministic box.
    renderWithAlgorithm('tunable_cc')
    fireEvent.change(kfValueBox(), { target: { value: '1.7' } })
    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: 'tunable' } })

    expect(screen.getByText(/Target Prefactor \(kf\): 1\.70/)).toBeTruthy()
  })
})
