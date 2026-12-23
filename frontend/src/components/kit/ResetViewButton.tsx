'use client'

/**
 * ResetViewButton — restores a chart's framing (#485).
 *
 * Plotly already performs this action: its floating modebar carries "Reset
 * axes". The problem is that the modebar is a row of unlabelled glyphs that
 * only appears while the pointer is over the plot, and in `FractalPlot` and
 * `BoxCountingAnalysis` the neighbouring "Autoscale" item was removed, so a
 * reader is left with one cryptic icon to guess at. This control is the same
 * action with a name, in the panel's own controls, reachable by keyboard.
 *
 * It restores the VIEW and nothing else: the axes go back to autorange.
 * Background, legend position and the regression-range sliders are settings,
 * not framing, and each already has its own control — folding them in here
 * would make one button mean two different things.
 *
 * Why a container ref instead of a plot ref: a panel can hold more than one
 * graph (the FRAKTAL batch shows four histograms side by side), and the user
 * reads that panel as one picture. The button resets every chart it contains.
 *
 * `window.Plotly` is how the rest of this codebase reaches the library (the
 * image export does the same): the charts are imported dynamically with
 * `ssr: false`, so the global may not be there yet. A click in that window is
 * a no-op — never a crash on an undefined global.
 *
 * #480 lives in this file's design: the handler is memoized and the component
 * hands Plotly nothing per render, so adding it to a chart cannot reintroduce
 * the render loop that froze the simulation page.
 */
import { useCallback, type RefObject } from 'react'
import { Undo2 } from 'lucide-react'

import { Button } from '@/components/ui/button'

interface PlotlyGlobal {
  relayout: (element: HTMLElement, update: Record<string, unknown>) => void
}

export interface ResetViewButtonProps {
  /** The element wrapping the chart(s) this button restores. */
  containerRef: RefObject<HTMLElement | null>
  /** Defaults to "Reset view"; a panel may prefer "Reset axes". */
  label?: string
  className?: string
}

/** The framing, and only the framing. */
const AUTORANGE = { 'xaxis.autorange': true, 'yaxis.autorange': true }

export function ResetViewButton({
  containerRef,
  label = 'Reset view',
  className,
}: ResetViewButtonProps) {
  const handleReset = useCallback(() => {
    // SAFETY: plotly.js attaches itself to `window.Plotly` when its bundle
    // loads, but it is loaded through `next/dynamic` with `ssr: false`, so
    // the global is absent until then and TypeScript has no declaration for
    // it. The cast asserts only the shape this file uses (`relayout`), and
    // the guard below treats "not there yet" as the normal case rather than
    // trusting the assertion. The image export in `FractalPlot` and
    // `BoxCountingAnalysis` reaches the library the same way.
    const plotly = (window as unknown as { Plotly?: PlotlyGlobal }).Plotly
    if (!plotly?.relayout) return

    const container = containerRef.current
    if (!container) return

    const plots = container.querySelectorAll<HTMLElement>('.js-plotly-plot')
    plots.forEach((plot) => {
      plotly.relayout(plot, { ...AUTORANGE })
    })
  }, [containerRef])

  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      onClick={handleReset}
      className={className}
      title="Restore the original zoom and pan"
    >
      <Undo2 className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
      {label}
    </Button>
  )
}
