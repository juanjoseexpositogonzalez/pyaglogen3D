/**
 * #461 — the breadcrumb touch-target recipe.
 *
 * The 42px hit area (py-3) and its margin compensation (-mt-3, mb-2, -mx-2,
 * px-2) live in one constant used by every "Back to ..." breadcrumb; this
 * witness fails if any token is dropped.
 */
import { describe, expect, it } from 'vitest'

import { BREADCRUMB_LINK_CLASS } from '@/lib/breadcrumbLink'

describe('BREADCRUMB_LINK_CLASS (#461)', () => {
  it('carries the 42px target and its compensation tokens', () => {
    for (const token of ['py-3', '-mt-3', 'mb-2', '-mx-2', 'px-2', 'rounded']) {
      expect(BREADCRUMB_LINK_CLASS.split(' ')).toContain(token)
    }
  })
})
