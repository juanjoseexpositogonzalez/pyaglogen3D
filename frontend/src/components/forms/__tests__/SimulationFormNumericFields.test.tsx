import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { SimulationForm } from '../SimulationForm'

// #517 (S4): a numeric field can be left empty while typing. An empty or
// out-of-range field blocks the submit with a message next to the field,
// instead of silently putting a default back (`parseInt(...) || 200`).

function renderWithAlgorithm(algorithm: string) {
  const onSubmit = vi.fn()
  render(<SimulationForm onSubmit={onSubmit} />)
  fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: algorithm } })
  return { onSubmit }
}

const submit = () => fireEvent.click(screen.getByRole('button', { name: /run simulation/i }))

// [algorithm, input id, payload key, a valid value, an out-of-range value]
const FIELDS: Array<[string, string, string, string, string]> = [
  ['tunable_cc', 'n_particles', 'n_particles', '200', '5'],
  ['fracval', 'primary_diameter', 'primary_particle_diameter_nm', '200', '5000'],
  ['dla', 'lattice_size', 'lattice_size', '200', '20'],
  ['tunable_cc', 'max_rotation_attempts', 'max_rotation_attempts', '200', '500'],
  ['gcca', 'max_placement_attempts', 'max_placement_attempts', '200', '50'],
  ['cca', 'box_size', 'box_size', '200', '5'],
]

describe.each(FIELDS)('SimulationForm — %s / %s (#517 S4)', (algorithm, id, key, valid, outOfRange) => {
  const input = () => document.getElementById(id) as HTMLInputElement
  const message = () => document.getElementById(`${id}-error`)

  it('can be emptied and then take «200»', async () => {
    const { onSubmit } = renderWithAlgorithm(algorithm)
    fireEvent.change(input(), { target: { value: '' } })
    expect(input().value).toBe('')

    fireEvent.change(input(), { target: { value: valid } })
    expect(input().value).toBe(valid)

    submit()
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0].parameters[key]).toBe(Number(valid))
  })

  it('blocks the submit while empty, with a message next to the field', () => {
    const { onSubmit } = renderWithAlgorithm(algorithm)
    fireEvent.change(input(), { target: { value: '' } })
    submit()

    expect(onSubmit).not.toHaveBeenCalled()
    expect(message()?.textContent).toMatch(/required/i)
    expect(input().getAttribute('aria-describedby')).toBe(`${id}-error`)
    expect(input().getAttribute('aria-invalid')).toBe('true')
  })

  it('blocks the submit when out of range, without replacing the number', () => {
    const { onSubmit } = renderWithAlgorithm(algorithm)
    fireEvent.change(input(), { target: { value: outOfRange } })
    submit()

    expect(onSubmit).not.toHaveBeenCalled()
    expect(input().value).toBe(outOfRange)
    expect(message()?.textContent).toMatch(/between/i)
  })
})

describe('SimulationForm — numeric fields keep their programmatic updates (#517 S4)', () => {
  it('still resets the particle count when leaving the limiting case', () => {
    renderWithAlgorithm('limiting')
    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: 'tunable_cc' } })
    expect((document.getElementById('n_particles') as HTMLInputElement).value).toBe('1000')
  })

  it('drops a stale draft when leaving and re-entering the limiting case sets the same count', () => {
    renderWithAlgorithm('dla')
    const box = () => document.getElementById('n_particles') as HTMLInputElement
    fireEvent.change(box(), { target: { value: '5' } })
    expect(box().value).toBe('5')

    const algo = screen.getAllByRole('combobox')[0]
    fireEvent.change(algo, { target: { value: 'limiting' } })
    fireEvent.change(algo, { target: { value: 'dla' } })

    expect(box().value).toBe('1000')
  })

  it('shows no message before the reader leaves or submits', () => {
    renderWithAlgorithm('dla')
    fireEvent.change(document.getElementById('lattice_size')!, { target: { value: '' } })
    expect(document.getElementById('lattice_size-error')).toBeNull()

    fireEvent.blur(document.getElementById('lattice_size')!)
    expect(document.getElementById('lattice_size-error')?.textContent).toMatch(/required/i)
  })
})
