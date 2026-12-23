/**
 * #480 — the mode-change notification must not drive an infinite render loop.
 *
 * What it cost: on the simulation page this loop re-rendered the tree without
 * pause, which handed Plotly a new `layout`/`config` object on every pass and
 * put it in a permanent redraw (~33k DOM mutations/s, 48% CPU). The redraws
 * chain on promises — microtasks — and a microtask chain that never yields
 * starves the MACROtask queue. React 18 schedules transitions on a
 * MessageChannel, which is a macrotask, so every App Router navigation stopped
 * committing: clicking any link did nothing at all (measured: MessageChannel
 * delay 1027 ms on that page against 4 ms on a healthy one). The page looked
 * frozen, with no error anywhere, because React only warns about this in a
 * development build.
 *
 * The contract pinned here is the one the component owes its parent: the
 * notification fires for REAL mode/config changes, and a parent that passes a
 * fresh callback identity on every render — which any component does unless it
 * remembers to memoize — cannot turn that into a loop.
 */
import { render, screen } from '@testing-library/react'
import { useCallback, useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { ProjectionControls } from '../ProjectionControls'

/**
 * A parent that behaves exactly like the simulation page did: it stores what
 * the child reports (always as FRESH objects, so the state identity always
 * changes) and it does NOT memoize the callback.
 */
function LoopingParent({ onCall }: { onCall: () => void }) {
  const [, setMode] = useState('grid')
  const [, setConfig] = useState<Record<string, number>>({})
  const [, setDirections] = useState<unknown[]>([])

  const handleModeChange = (mode: string, config: Record<string, number>) => {
    onCall()
    // The loop is unbounded in a real browser: it has to be stopped here or
    // the test worker hangs instead of reporting (that is what the defect
    // does to the page). Throwing turns "hangs forever" into "fails".
    if (callCount > LOOP_CEILING) {
      throw new Error(
        `onModeChange fired ${callCount} times on mount — the notification is looping`
      )
    }
    setMode(mode)
    setConfig({ ...config })
    setDirections([])
  }

  return (
    <ProjectionControls
      onPreview={() => {}}
      onModeChange={handleModeChange as never}
    />
  )
}

const LOOP_CEILING = 20
let callCount = 0

describe('#480 ProjectionControls mode notification', () => {
  it('does not loop when the parent passes a new callback identity every render', () => {
    callCount = 0
    const onCall = vi.fn(() => {
      callCount += 1
    })

    expect(() => render(<LoopingParent onCall={onCall} />)).not.toThrow()

    // With the defect this ran until React's 50-update ceiling and warned
    // "Maximum update depth exceeded"; the page then never stopped rendering.
    expect(onCall.mock.calls.length).toBeLessThanOrEqual(2)
    // and the component really did render (the loop is not "fixed" by it
    // failing to mount)
    expect(screen.getAllByText(/projection/i).length).toBeGreaterThan(0)
  })

  it('still notifies the parent once on mount with the initial mode and config', () => {
    const seen: Array<[string, Record<string, number>]> = []
    const stable = vi.fn((mode: string, config: Record<string, number>) => {
      seen.push([mode, config])
    })

    function StableParent() {
      const cb = useCallback(stable, [])
      return <ProjectionControls onPreview={() => {}} onModeChange={cb as never} />
    }

    render(<StableParent />)

    expect(seen.length).toBe(1)
    expect(seen[0][0]).toBe('grid')
    // The grid default the component documents: 10 azimuths x 5 elevations.
    expect(seen[0][1]).toEqual({ n_az: 10, n_el: 5 })
  })
})
