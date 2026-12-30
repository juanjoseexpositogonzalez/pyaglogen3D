import { describe, expect, it } from 'vitest'

import {
  buildFraktalStudyConfig,
  DEFAULT_FRAKTAL_FIELDS,
  fraktalViewCount,
} from '../fraktalStudyConfig'

describe('buildFraktalStudyConfig (#512)', () => {
  it('builds the default angle-step grid', () => {
    expect(buildFraktalStudyConfig(DEFAULT_FRAKTAL_FIELDS)).toEqual({
      algorithm: 'granulated_2012',
      mode: 'grid',
      config: { img_size: 512, az_step: 30, el_step: 30 },
    })
  })

  it('builds the point grid of #497, clamped to the backend caps', () => {
    const cfg = buildFraktalStudyConfig({
      ...DEFAULT_FRAKTAL_FIELDS,
      gridBy: 'points',
      nAz: '999',
      nEl: '1',
    })
    expect(cfg.config).toEqual({ img_size: 512, n_az: 360, n_el: 2 })
  })

  it('builds fibonacci with the voxel algorithm', () => {
    const cfg = buildFraktalStudyConfig({
      ...DEFAULT_FRAKTAL_FIELDS,
      algorithm: 'voxel_2018',
      mode: 'fibonacci',
      fibN: '40',
      imgSize: '256',
    })
    expect(cfg).toEqual({ algorithm: 'voxel_2018', mode: 'fibonacci', config: { img_size: 256, n: 40 } })
  })

  it('falls back to the default for an emptied field', () => {
    const cfg = buildFraktalStudyConfig({ ...DEFAULT_FRAKTAL_FIELDS, azStep: '', imgSize: '' })
    expect(cfg.config).toEqual({ img_size: 512, az_step: 30, el_step: 30 })
  })

  it('counts projections as the backend does', () => {
    expect(fraktalViewCount(buildFraktalStudyConfig(DEFAULT_FRAKTAL_FIELDS))).toBe(84)
    expect(
      fraktalViewCount(buildFraktalStudyConfig({ ...DEFAULT_FRAKTAL_FIELDS, gridBy: 'points' })),
    ).toBe(32)
  })
})
