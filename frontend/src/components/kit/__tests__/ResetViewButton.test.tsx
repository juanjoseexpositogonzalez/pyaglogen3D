/**
 * #485 — the shared "restore the view" control.
 *
 * Plotly already carries a "Reset axes" item in the modebar it floats on
 * hover, but it is an unlabelled icon that appears only while the pointer is
 * over the chart: in practice nobody finds it, and in two of our charts the
 * neighbouring "Autoscale" item was removed, leaving a single cryptic glyph.
 * This control is the same action, said out loud and reachable by keyboard.
 *
 * What it restores is the VIEW only (D1): the axes go back to autorange.
 * Background, legend position and the regression-range sliders are the
 * chart's settings, not its framing, and they are deliberately left alone.
 */
import { createRef } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ResetViewButton } from '../ResetViewButton'

type PlotlyStub = { relayout: ReturnType<typeof vi.fn> }

function withPlotly(): PlotlyStub {
  const stub = { relayout: vi.fn() }
  ;(window as unknown as { Plotly?: PlotlyStub }).Plotly = stub
  return stub
}

/** A container holding `count` rendered Plotly graphs, as the panels do. */
function Harness({ count, label }: { count: number; label?: string }) {
  const ref = createRef<HTMLDivElement>()
  return (
    <div>
      <ResetViewButton containerRef={ref} label={label} />
      <div ref={ref}>
        {Array.from({ length: count }, (_, i) => (
          <div key={i} className="js-plotly-plot" data-testid={`plot-${i}`} />
        ))}
      </div>
    </div>
  )
}

afterEach(() => {
  delete (window as unknown as { Plotly?: PlotlyStub }).Plotly
})

describe('ResetViewButton', () => {
  it('is a real button with an accessible name, not a bare icon', () => {
    withPlotly()
    render(<Harness count={1} />)

    const button = screen.getByRole('button', { name: /reset view/i })
    expect(button.tagName).toBe('BUTTON')
  })

  it('restores the axes to autorange on the chart inside its container', () => {
    const plotly = withPlotly()
    render(<Harness count={1} />)

    fireEvent.click(screen.getByRole('button', { name: /reset view/i }))

    expect(plotly.relayout).toHaveBeenCalledTimes(1)
    const [element, update] = plotly.relayout.mock.calls[0]
    expect((element as HTMLElement).className).toContain('js-plotly-plot')
    expect(update).toEqual({ 'xaxis.autorange': true, 'yaxis.autorange': true })
  })

  it('restores every chart of a multi-plot panel (the batch distributions)', () => {
    const plotly = withPlotly()
    render(<Harness count={4} />)

    fireEvent.click(screen.getByRole('button', { name: /reset view/i }))

    expect(plotly.relayout).toHaveBeenCalledTimes(4)
  })

  it('takes a label, because one panel says "view" and another says "axes"', () => {
    withPlotly()
    render(<Harness count={1} label="Reset axes" />)

    expect(screen.getByRole('button', { name: /reset axes/i })).toBeTruthy()
  })

  it('does nothing — and does not throw — before Plotly has loaded', () => {
    // The chart is imported dynamically with ssr: false, so a click landing
    // in that window must be a no-op, not a crash on an undefined global.
    render(<Harness count={1} />)

    expect(() =>
      fireEvent.click(screen.getByRole('button', { name: /reset view/i }))
    ).not.toThrow()
  })

  it('does nothing when the container holds no chart yet', () => {
    const plotly = withPlotly()
    render(<Harness count={0} />)

    fireEvent.click(screen.getByRole('button', { name: /reset view/i }))
    expect(plotly.relayout).not.toHaveBeenCalled()
  })
})
