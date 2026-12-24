/**
 * #485 R2/R3 — the reset control is actually present in the charts, and
 * adding it cannot bring back the loop of #480.
 *
 * R2 is the boring half: a control that exists in the kit and in nobody's
 * panel restores nothing. These render the charts the way their own suites
 * do and look for the button by its accessible name, which is also the only
 * way a keyboard user reaches it.
 *
 * R3 is the half with history. #480 was an effect that depended on a
 * callback's identity, so a parent that built its handler inline re-ran it
 * forever; the symptom was a page whose links stopped working. The guard
 * here is structural: mounting this button must cost its parent exactly one
 * render, and it must hand that parent nothing that changes per render.
 */
import { useRef } from 'react'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ResetViewButton } from '@/components/kit/ResetViewButton'
import { RgEvolutionChart } from '../RgEvolutionChart'

vi.mock('react-plotly.js', () => ({
  default: () => <div data-testid="plotly" className="js-plotly-plot" />,
}))

describe('#485 the charts carry the control', () => {
  it('single-series Rg evolution offers it (its modebar is disabled, so this is the only way back)', () => {
    render(<RgEvolutionChart rgEvolution={[1, 2, 4]} parameters={{}} />)
    expect(screen.getByRole('button', { name: /reset view/i })).toBeTruthy()
  })

  it('multi-series Rg evolution offers it too', () => {
    render(
      <RgEvolutionChart
        series={[
          { label: 'Sim A', color: '#4E79A7', rgEvolution: [1, 2, 4] },
          { label: 'Sim B', color: '#F28E2B', rgEvolution: [1, 1.5, 3] },
        ]}
      />
    )
    expect(screen.getByRole('button', { name: /reset view/i })).toBeTruthy()
  })
})

describe('#485 R3 — the control cannot reintroduce the #480 loop', () => {
  it('costs its parent exactly one render on mount', () => {
    const renders = vi.fn()

    function CountingParent() {
      renders()
      const ref = useRef<HTMLDivElement>(null)
      return (
        <div>
          <ResetViewButton containerRef={ref} />
          <div ref={ref} />
        </div>
      )
    }

    render(<CountingParent />)

    // The defect of #480 showed up exactly here: a child that notifies its
    // parent from an effect turned one mount into an unbounded loop. This
    // button holds no effect at all, so one mount is one render.
    expect(renders).toHaveBeenCalledTimes(1)
  })
})
