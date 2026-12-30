import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, within, waitFor } from '@testing-library/react'
import { SimulationForm } from '../SimulationForm'

// #517 (S3): in the single-agglomerate form, `tunable_cc` takes Df and kf only
// through the distribution selector — no slider for either — and the dimers
// gates read the end of an open distribution that fires them.

function renderTunableCc() {
  const onSubmit = vi.fn()
  render(<SimulationForm onSubmit={onSubmit} />)
  fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: 'tunable_cc' } })
  return { onSubmit }
}

/** The selector block rendered under a distribution label (`target_df` / `target_kf`). */
const selector = (label: 'target_df' | 'target_kf') => {
  const node = screen.getByText(label, { selector: 'label' }).parentElement
  if (!node) throw new Error(`no selector for ${label}`)
  return within(node)
}

const setMode = (label: 'target_df' | 'target_kf', mode: 'fixed' | 'normal' | 'uniform') =>
  fireEvent.change(screen.getByLabelText(`${label}: modo de distribución`), {
    target: { value: mode },
  })

const type = (label: 'target_df' | 'target_kf', box: string, value: string) =>
  fireEvent.change(selector(label).getByLabelText(box), { target: { value } })

const submit = () => fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))

const seedControl = () => screen.getByLabelText(/seed type/i) as HTMLSelectElement

describe('SimulationForm — Df and kf only through the distribution selector (#517 S3)', () => {
  it('renders no Df or kf slider for tunable_cc', () => {
    renderTunableCc()

    expect(screen.queryByText(/Target Fractal Dimension \(Df\)/)).toBeNull()
    expect(screen.queryByText(/Target Prefactor \(kf\)/)).toBeNull()
    expect(document.querySelectorAll('input[type="range"]').length).toBe(0)
    // Both selectors are there instead, «Determinista» being a number box.
    expect((selector('target_df').getByLabelText('valor') as HTMLInputElement).value).toBe('1.8')
    expect((selector('target_kf').getByLabelText('valor') as HTMLInputElement).value).toBe('1.3')
  })

  it('keeps the Df slider for the algorithms that are not tunable_cc', () => {
    render(<SimulationForm onSubmit={vi.fn()} />)
    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: 'tunable' } })

    expect(screen.getByText(/Target Fractal Dimension \(Df\)/)).toBeTruthy()
    expect(screen.queryByText('target_df', { selector: 'label' })).toBeNull()
  })

  it('sends the deterministic Df and kf as distributions and as scalars', async () => {
    const { onSubmit } = renderTunableCc()
    type('target_df', 'valor', '2.1')
    type('target_kf', 'valor', '1.6')
    submit()

    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    const p = onSubmit.mock.calls[0][0].parameters
    expect(p.target_df_distribution).toEqual({ mode: 'fixed', value: 2.1 })
    expect(p.target_kf_distribution).toEqual({ mode: 'fixed', value: 1.6 })
    expect(p.target_df).toBe(2.1)
    expect(p.target_kf).toBe(1.6)
  })

  it('sends the chosen open distributions, with the scalars at their centre', async () => {
    const { onSubmit } = renderTunableCc()
    setMode('target_df', 'uniform')
    type('target_df', 'mínimo', '1.6')
    type('target_df', 'máximo', '2.2')
    setMode('target_kf', 'normal')
    type('target_kf', 'media', '1.5')
    type('target_kf', 'desviación', '0.1')
    submit()

    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    const p = onSubmit.mock.calls[0][0].parameters
    expect(p.target_df_distribution).toEqual({ mode: 'uniform', min: 1.6, max: 2.2 })
    expect(p.target_kf_distribution).toEqual({ mode: 'normal', mean: 1.5, std: 0.1 })
    expect(p.target_df).toBeCloseTo(1.9, 10)
    expect(p.target_kf).toBe(1.5)
  })

  it('does not send a Df distribution for the other algorithms', async () => {
    const onSubmit = vi.fn()
    render(<SimulationForm onSubmit={onSubmit} />)
    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: 'tunable' } })
    submit()

    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    const p = onSubmit.mock.calls[0][0].parameters
    expect(p.target_df_distribution).toBeUndefined()
    expect(p.target_df).toBe(1.8)
  })

  it('refuses a Df outside 1.0–3.0 and says which field', () => {
    const { onSubmit } = renderTunableCc()
    type('target_df', 'valor', '3.5')
    submit()

    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByRole('alert').textContent).toMatch(/fractal dimension distribution/i)
    expect(screen.getByRole('alert').textContent).toMatch(/between 1\.0 and 3\.0/)
  })

  it.each([
    ['2.5', '0.25'],
    ['1.3', '0.13'],
  ])('refuses a normal Df whose mean ± 3σ leaves 1.0–3.0 (mean %s, std %s)', (mean, std) => {
    const { onSubmit } = renderTunableCc()
    setMode('target_df', 'normal')
    type('target_df', 'media', mean)
    type('target_df', 'desviación', std)
    submit()

    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByRole('alert').textContent).toMatch(/fractal dimension distribution/i)
    expect(screen.getByRole('alert').textContent).toMatch(/1\.0 and 3\.0/)
  })

  it('accepts a normal Df whose mean ± 3σ fits 1.0–3.0', async () => {
    const { onSubmit } = renderTunableCc()
    setMode('target_df', 'normal')
    type('target_df', 'media', '1.8')
    type('target_df', 'desviación', '0.1')
    submit()

    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
  })

  it('refuses an empty Df box', () => {
    const { onSubmit } = renderTunableCc()
    type('target_df', 'valor', '')
    submit()

    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByRole('alert').textContent).toMatch(/is required/i)
  })
})

describe('SimulationForm — the dimers gates read the end of an open Df distribution (#517 S3)', () => {
  it('fires the low gate when a uniform Df reaches below 1.4', async () => {
    const { onSubmit } = renderTunableCc()
    setMode('target_df', 'uniform')
    type('target_df', 'mínimo', '1.3')
    type('target_df', 'máximo', '2.0')

    expect(seedControl().value).toBe('dimers')
    expect(seedControl().disabled).toBe(true)
    submit()
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0].parameters.seed_type).toBe('dimers')
  })

  it('fires the high gate when a uniform Df reaches 2.7', () => {
    renderTunableCc()
    setMode('target_df', 'uniform')
    type('target_df', 'mínimo', '2.0')
    type('target_df', 'máximo', '2.8')

    expect(seedControl().value).toBe('dimers')
    expect(seedControl().disabled).toBe(true)
  })

  it('fires the high gate on a normal Df whose mean + 3σ reaches 2.7', () => {
    renderTunableCc()
    setMode('target_df', 'normal')
    type('target_df', 'media', '2.5')
    type('target_df', 'desviación', '0.1')

    expect(seedControl().value).toBe('dimers')
  })

  it('fires the low gate on a normal Df whose mean − 3σ is below 1.4', () => {
    renderTunableCc()
    setMode('target_df', 'normal')
    type('target_df', 'media', '1.6')
    type('target_df', 'desviación', '0.1')

    expect(seedControl().value).toBe('dimers')
  })

  it('stays open when a normal Df stays inside the band at ± 3σ', () => {
    renderTunableCc()
    setMode('target_df', 'normal')
    type('target_df', 'media', '2.0')
    type('target_df', 'desviación', '0.1')

    expect(seedControl().value).toBe('monomers')
    expect(seedControl().disabled).toBe(false)
  })
})
