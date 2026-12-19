import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { SimulationForm } from '../SimulationForm'

// ---------------------------------------------------------------------------
// P5.3 + P5.4 + P5.5 — Distribution integration in SimulationForm (PYA-15)
// ---------------------------------------------------------------------------

/**
 * Helper: renders the form and selects an algorithm.
 */
function renderWithAlgorithm(algorithm: string) {
  const onSubmit = vi.fn()
  render(<SimulationForm onSubmit={onSubmit} />)

  const algorithmSelect = screen.getAllByRole('combobox')[0] as HTMLSelectElement
  fireEvent.change(algorithmSelect, { target: { value: algorithm } })

  return { onSubmit }
}

describe('SimulationForm — dpo distribution (PYA-15 P5.3-P5.5)', () => {
  // -----------------------------------------------------------------------
  // dpo selector: always visible for tunable_cc
  // -----------------------------------------------------------------------
  it('renders no per-run dpo selector for tunable_cc (#460 S4/D2)', () => {
    renderWithAlgorithm('tunable_cc')

    // The per-run dpo selector is superseded by the shared per-primary
    // nm selector; the label "dpo" is gone from the form.
    expect(screen.queryByText('dpo')).toBeNull()
    // The shared selector is present instead.
    expect(screen.getByText('Primary particle size (nm)')).toBeDefined()
  })

  it('does NOT render dpo distribution selector for dla algorithm', () => {
    renderWithAlgorithm('dla')

    expect(screen.queryByText('dpo')).toBeNull()
  })

  // -----------------------------------------------------------------------
  // target_kf selector: only visible for tunable_cc
  // -----------------------------------------------------------------------
  it('renders target_kf distribution selector for tunable_cc algorithm', () => {
    renderWithAlgorithm('tunable_cc')

    expect(screen.getByText('target_kf')).toBeDefined()
  })

  it('does NOT render target_kf distribution selector for tunable (PC) algorithm', () => {
    renderWithAlgorithm('tunable')

    expect(screen.queryByText('target_kf')).toBeNull()
  })

  // -----------------------------------------------------------------------
  // Default mode is fixed (Determinista)
  // -----------------------------------------------------------------------
  it('defaults to Determinista mode for dpo in tunable_cc', () => {
    renderWithAlgorithm('tunable_cc')

    // Find the distribution selects (mode dropdowns with "Determinista")
    const selects = screen.getAllByRole('combobox') as HTMLSelectElement[]
    const distSelects = selects.filter((s) =>
      Array.from(s.options).some((o) => o.textContent === 'Determinista')
    )

    // All distribution selects should default to "fixed"
    for (const sel of distSelects) {
      expect(sel.value).toBe('fixed')
    }
  })

  // -----------------------------------------------------------------------
  // Payload includes dpo_distribution in correct shape
  // -----------------------------------------------------------------------
  it('payload includes primary_size (nm) instead of dpo_distribution (#460)', async () => {
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    const submitBtn = screen.getByRole('button', { name: /run simulation/i })
    fireEvent.click(submitBtn)

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })

    const payload = onSubmit.mock.calls[0][0]
    // The form no longer writes the per-run dpo_distribution; the
    // per-primary nm spec travels under primary_size.
    expect(payload.parameters.dpo_distribution).toBeUndefined()
    expect(payload.parameters.primary_size).toBeDefined()
    expect(payload.parameters.primary_size.mode).toBe('fixed')
    expect(typeof payload.parameters.primary_size.value).toBe('number')
  })

  // -----------------------------------------------------------------------
  // Payload includes scalar radius_min/max when fixed mode (backward compat)
  // -----------------------------------------------------------------------
  it('payload no longer writes the radius_min/max ratio aliases (#460 D2)', async () => {
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    const submitBtn = screen.getByRole('button', { name: /run simulation/i })
    fireEvent.click(submitBtn)

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })

    const payload = onSubmit.mock.calls[0][0]
    // The ratio mechanism is gone from the form; the backend still
    // accepts the keys for legacy clients, but the form does not write them.
    expect(payload.parameters.radius_min).toBeUndefined()
    expect(payload.parameters.radius_max).toBeUndefined()
  })

  // -----------------------------------------------------------------------
  // Payload includes target_kf_distribution when tunable_cc
  // -----------------------------------------------------------------------
  it('payload includes target_kf_distribution for tunable_cc', async () => {
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    const submitBtn = screen.getByRole('button', { name: /run simulation/i })
    fireEvent.click(submitBtn)

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.target_kf_distribution).toBeDefined()
    expect(payload.parameters.target_kf_distribution.mode).toBe('fixed')
    expect(typeof payload.parameters.target_kf_distribution.value).toBe('number')
  })

  // -----------------------------------------------------------------------
  // Payload includes scalar target_kf when fixed mode (backward compat)
  // -----------------------------------------------------------------------
  it('payload includes scalar target_kf when kf mode is fixed', async () => {
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    const submitBtn = screen.getByRole('button', { name: /run simulation/i })
    fireEvent.click(submitBtn)

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.target_kf).toBeDefined()
    expect(typeof payload.parameters.target_kf).toBe('number')
  })

  // -----------------------------------------------------------------------
  // dpo_distribution NOT included for non-tunable_cc algorithms
  // -----------------------------------------------------------------------
  it('payload does NOT include dpo_distribution for dla', async () => {
    const { onSubmit } = renderWithAlgorithm('dla')

    const submitBtn = screen.getByRole('button', { name: /run simulation/i })
    fireEvent.click(submitBtn)

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.dpo_distribution).toBeUndefined()
  })
})

describe('an empty distribution box refuses the submit (#243)', () => {
  it('blocks the request and says which distribution is incomplete', () => {
    // Found in review: the box travelled as `{"mode":"fixed","value":null}` inside
    // `parameters`, which the backend's own validator never sees — the engine then
    // ran on a radius nobody typed. The submit is the gate.
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    // Two selectors carry that label — dpo and the prefactor — and the dpo one is
    // the first in the form.
    fireEvent.change(screen.getAllByLabelText('valor')[0], { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))

    expect(onSubmit).not.toHaveBeenCalled()
    const alert = screen.getByRole('alert')
    expect(alert.textContent).toMatch(/primary particle size distribution/i)
    expect(alert.textContent).toMatch(/is required/i)
  })

  it('lets the request through once the box holds a number again', () => {
    const { onSubmit } = renderWithAlgorithm('tunable_cc')

    fireEvent.change(screen.getAllByLabelText('valor')[0], { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))
    expect(onSubmit).not.toHaveBeenCalled()

    fireEvent.change(screen.getAllByLabelText('valor')[0], { target: { value: '1.2' } })
    fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))

    expect(onSubmit).toHaveBeenCalledTimes(1)
  })
})
