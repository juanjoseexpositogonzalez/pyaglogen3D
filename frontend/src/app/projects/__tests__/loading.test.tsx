/**
 * #461 — route-level loading fallback for /projects (JD-B-001).
 */
import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'

import Loading from '../loading'

describe('/projects loading fallback (#461)', () => {
  it('renders a visible loading state', () => {
    render(<Loading />)
    expect(screen.getByText('Loading...')).toBeTruthy()
  })
})
