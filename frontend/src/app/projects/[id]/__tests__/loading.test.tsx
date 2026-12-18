/**
 * #461 — route-level loading fallback for /projects/[id].
 *
 * Next 14 App Router commits a soft navigation (and its URL) only once the
 * destination RSC payload is ready; without a loading.tsx the frame stays
 * frozen and the link reads as dead on a slow device. This witness pins the
 * fallback file so removing it fails here.
 */
import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'

import Loading from '../loading'

describe('/projects/[id] loading fallback (#461)', () => {
  it('renders a visible loading state', () => {
    render(<Loading />)
    expect(screen.getByText('Loading project...')).toBeTruthy()
  })
})
