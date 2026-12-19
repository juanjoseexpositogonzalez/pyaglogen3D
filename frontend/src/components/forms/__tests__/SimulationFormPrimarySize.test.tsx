import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { SimulationForm } from '../SimulationForm'

// ---------------------------------------------------------------------------
// #460 T4 — Primary size distribution in nm (S1, S4, S5, D3)
//
// The size spec IS the mono/poly choice: "Determinista" (fixed nm) is the
// monodisperse flow; Normal/Uniforme sample each primary's diameter. The
// old "Polydisperse" toggle and the radius-ratio section are gone.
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

function submit() {
  fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))
}

/** The primary-size selector's mode dropdown (labelled by the form). */
function modeSelect() {
  return screen.getByLabelText('Primary particle size (nm): modo de distribución')
}

describe('SimulationForm — primary size distribution in nm (#460 T4)', () => {
  // -----------------------------------------------------------------------
  // D3: the toggle and the ratio section are replaced by the selector
  // -----------------------------------------------------------------------
  it('replaces the polydisperse toggle with the nm distribution selector', () => {
    renderWithAlgorithm('dla')

    expect(screen.getByText('Primary particle size (nm)')).toBeDefined()
    expect(screen.queryByText('Polydisperse')).toBeNull()
    expect(screen.queryByText('Monodisperse')).toBeNull()
  })

  it('shows the selector for gcca (S5 — the old toggle excluded it)', () => {
    renderWithAlgorithm('gcca')

    expect(screen.getByText('Primary particle size (nm)')).toBeDefined()
  })

  it('keeps the plain diameter field for fracval and no selector (S5)', () => {
    renderWithAlgorithm('fracval')

    expect(screen.getByLabelText('Primary Particle Diameter (nm)')).toBeDefined()
    expect(screen.queryByText('Primary particle size (nm)')).toBeNull()
  })

  // -----------------------------------------------------------------------
  // S1: the polydisperse flow offers only real distributions in nm
  // -----------------------------------------------------------------------
  it('payload carries a normal distribution in nm with its center as diameter', async () => {
    const { onSubmit } = renderWithAlgorithm('dla')

    fireEvent.change(modeSelect(), { target: { value: 'normal' } })
    fireEvent.change(screen.getByLabelText('media'), { target: { value: '30' } })
    fireEvent.change(screen.getByLabelText('desviación'), { target: { value: '5' } })
    submit()

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.primary_size).toEqual({
      mode: 'normal',
      mean: 30,
      std: 5,
    })
    expect(payload.parameters.primary_particle_diameter_nm).toBe(30)
    // The ratio mechanism is gone from the payload (D2/D3).
    expect(payload.parameters.radius_min).toBeUndefined()
    expect(payload.parameters.radius_max).toBeUndefined()
  })

  it('payload carries a uniform range in nm with its midpoint as diameter', async () => {
    const { onSubmit } = renderWithAlgorithm('ballistic')

    fireEvent.change(modeSelect(), { target: { value: 'uniform' } })
    fireEvent.change(screen.getByLabelText('mínimo'), { target: { value: '20' } })
    fireEvent.change(screen.getByLabelText('máximo'), { target: { value: '40' } })
    submit()

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.primary_size).toEqual({
      mode: 'uniform',
      min: 20,
      max: 40,
    })
    expect(payload.parameters.primary_particle_diameter_nm).toBe(30)
  })

  // -----------------------------------------------------------------------
  // S1: the deterministic diameter is the monodisperse flow — kept as the
  // selector's fixed mode, in nm.
  // -----------------------------------------------------------------------
  it('payload carries the fixed size in nm (monodisperse flow)', async () => {
    const { onSubmit } = renderWithAlgorithm('dla')

    fireEvent.change(screen.getByLabelText('valor'), { target: { value: '25' } })
    submit()

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.primary_size).toEqual({ mode: 'fixed', value: 25 })
    expect(payload.parameters.primary_particle_diameter_nm).toBe(25)
  })

  // -----------------------------------------------------------------------
  // S4/D2: the per-run dpo selector of tunable_cc is replaced by the shared
  // per-primary nm selector; the kf selector stays per-run.
  // -----------------------------------------------------------------------
  it('tunable_cc: no per-run dpo selector; primary size and kf stay', () => {
    renderWithAlgorithm('tunable_cc')

    expect(screen.queryByText('dpo')).toBeNull()
    expect(screen.getByText('target_kf')).toBeDefined()
    expect(screen.getByText('Primary particle size (nm)')).toBeDefined()
  })

  // -----------------------------------------------------------------------
  // Engine parity: 3σ >= μ would let the truncated normal reach zero —
  // refused at the boundary (engine + backend already refuse it).
  // -----------------------------------------------------------------------
  it('refuses 3σ >= μ with a readable message and blocks the submit', () => {
    const { onSubmit } = renderWithAlgorithm('dla')

    fireEvent.change(modeSelect(), { target: { value: 'normal' } })
    fireEvent.change(screen.getByLabelText('media'), { target: { value: '30' } })
    fireEvent.change(screen.getByLabelText('desviación'), { target: { value: '10' } })
    submit()

    expect(onSubmit).not.toHaveBeenCalled()
    const alert = screen.getByRole('alert')
    expect(alert.textContent).toMatch(/3/)
    expect(alert.textContent).toMatch(/σ|std/i)
    expect(alert.textContent).toMatch(/zero|cero/i)
  })
})

// ---------------------------------------------------------------------------
// JD460 round 1 — the diameter mirror and the selector's algorithm scope
// ---------------------------------------------------------------------------

describe('SimulationForm — JD460 round 1 corrections', () => {
  function modeSelect() {
    return screen.getByLabelText('Primary particle size (nm): modo de distribución')
  }

  // A-001/B-001: algorithms without the selector keep their typed diameter
  it('fracval: the typed diameter IS the payload diameter (no hidden override)', async () => {
    const { onSubmit } = renderWithAlgorithm('fracval')

    fireEvent.change(screen.getByLabelText('Primary Particle Diameter (nm)'), {
      target: { value: '100' },
    })
    submit()

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.primary_particle_diameter_nm).toBe(100)
    // No hidden size spec travels for algorithms without the selector.
    expect(payload.parameters.primary_size).toBeUndefined()
  })

  // B-002: primary_size only travels for the 7 size algorithms
  it('box_rfa: no primary_size key in the payload', async () => {
    const { onSubmit } = renderWithAlgorithm('box_rfa')

    fireEvent.change(screen.getByLabelText('Primary Particle Diameter (nm)'), {
      target: { value: '80' },
    })
    submit()

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })

    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.primary_size).toBeUndefined()
    expect(payload.parameters.primary_particle_diameter_nm).toBe(80)
  })

  // A-006: switching away from a size algorithm does not leave a broken
  // hidden spec blocking the submit
  it('a stale broken spec under fracval does not block the submit (A-006)', async () => {
    const { onSubmit } = renderWithAlgorithm('dla')

    // Enter an invalid normal (3σ >= μ) under dla
    fireEvent.change(modeSelect(), { target: { value: 'normal' } })
    fireEvent.change(screen.getByLabelText('media'), { target: { value: '30' } })
    fireEvent.change(screen.getByLabelText('desviación'), { target: { value: '10' } })
    submit()
    expect(onSubmit).not.toHaveBeenCalled() // correctly refused under dla

    // Switch to fracval: the selector is gone; the hidden broken state
    // must not refuse a submit that no longer carries it
    const algorithmSelect = screen.getAllByRole('combobox')[0] as HTMLSelectElement
    fireEvent.change(algorithmSelect, { target: { value: 'fracval' } })
    submit()

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })
    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.primary_size).toBeUndefined()
  })
})

// ---------------------------------------------------------------------------
// JD4602 round 2 — A-002: a cleared hidden box must not dead-button the
// submit of an algorithm that never shows the selector
// ---------------------------------------------------------------------------

describe('SimulationForm — JD4602-A-002 cleared hidden box', () => {
  it('fracval submit proceeds when the hidden primarySize box is empty', async () => {
    const { onSubmit } = renderWithAlgorithm('dla')

    // Clear the fixed value under dla: an incomplete spec
    fireEvent.change(screen.getByLabelText('valor'), { target: { value: '' } })

    // Switch to fracval: the selector is gone
    const algorithmSelect = screen.getAllByRole('combobox')[0] as HTMLSelectElement
    fireEvent.change(algorithmSelect, { target: { value: 'fracval' } })
    submit()

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })
    const payload = onSubmit.mock.calls[0][0]
    expect(payload.parameters.primary_size).toBeUndefined()
  })
})
