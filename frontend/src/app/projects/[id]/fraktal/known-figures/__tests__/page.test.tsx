/** #333 — progressive Df page. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import React from 'react'

const mockGet = vi.fn()
vi.mock('@/lib/api', () => ({
  getKnownFiguresProgressive: (...a: unknown[]) => mockGet(...a),
}))
vi.mock('next/link', () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) =>
    React.createElement('a', { href }, children),
}))

import KnownFiguresPage from '../page'

const TABLE = [1.7967, 1.6955, 1.7758, 1.7984, 1.8523]
const THEORY = 1.892789260714372

function payload(n = 5) {
  return {
    figure: 'sierpinski_carpet',
    theoretical_df: THEORY,
    points: TABLE.slice(0, n).map((m, i) => ({
      level: i + 1,
      measured_df: m,
      theoretical_df: THEORY,
      error: m - THEORY,
      r_squared: 0.99,
    })),
  }
}

describe('known-figures progressive page (#333)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockGet.mockResolvedValue(payload())
  })

  it('shows the measured Df next to the theoretical one with the error per layer', async () => {
    render(<KnownFiguresPage params={{ id: 'p1' }} />)
    await waitFor(() =>
      expect(mockGet).toHaveBeenCalledWith('p1', 5, 'sierpinski_carpet')
    )
    const row5 = await screen.findByTestId('row-L5')
    expect(row5.textContent).toContain('1.8523')
    expect(row5.textContent).toContain('1.8928')
    expect(row5.textContent).toContain('0.0405')
    // the table has one row per layer and the theoretical value beside the measured
    expect(screen.getByTestId('row-L1').textContent).toContain('1.7967')
  })

  it('shows an error callout when the request fails', async () => {
    mockGet.mockRejectedValue(new Error('Project not found'))
    render(<KnownFiguresPage params={{ id: 'p1' }} />)
    expect(await screen.findByText('Project not found')).toBeTruthy()
  })
})
