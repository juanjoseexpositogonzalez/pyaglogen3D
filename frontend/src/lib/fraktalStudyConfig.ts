/**
 * #512 — the FRAKTAL configuration a batch study queues after each
 * simulation (`ParametricStudy.fraktal_config`).
 *
 * Same fields and bounds as the analyze-simulations panel (#456/#497): grid
 * by angle step or by number of points, fibonacci n, image size and the
 * analysis algorithm. Inputs are kept as strings so a field can be emptied
 * while typing; an empty or invalid field falls back to its default, and
 * numbers are clamped to the backend's bounds.
 */
import { GRID_MAX_AZ, GRID_MAX_EL } from '@/lib/projection-grid'

export type FraktalAlgorithm = 'granulated_2012' | 'voxel_2018'
export type FraktalMode = 'grid' | 'fibonacci'

export interface FraktalProjectionConfig {
  img_size: number
  az_step?: number
  el_step?: number
  n_az?: number
  n_el?: number
  n?: number
}

export interface FraktalStudyConfig {
  algorithm: FraktalAlgorithm
  mode: FraktalMode
  config: FraktalProjectionConfig
}

export interface FraktalFieldsState {
  algorithm: FraktalAlgorithm
  mode: FraktalMode
  gridBy: 'steps' | 'points'
  azStep: string
  elStep: string
  nAz: string
  nEl: string
  fibN: string
  imgSize: string
}

export const DEFAULT_FRAKTAL_FIELDS: FraktalFieldsState = {
  algorithm: 'granulated_2012',
  mode: 'grid',
  gridBy: 'steps',
  azStep: '30',
  elStep: '30',
  nAz: '10',
  nEl: '5',
  fibN: '50',
  imgSize: '512',
}

/** The backend's per-simulation projection cap (MAX_TOTAL_IMAGES). */
export const FRAKTAL_MAX_PROJECTIONS = 2000

function clampInt(raw: string, fallback: number, min: number, max: number): number {
  const value = Number(raw)
  if (raw.trim() === '' || !Number.isFinite(value)) return fallback
  return Math.min(max, Math.max(min, Math.round(value)))
}

export function buildFraktalStudyConfig(state: FraktalFieldsState): FraktalStudyConfig {
  const config: FraktalProjectionConfig = { img_size: clampInt(state.imgSize, 512, 64, 2048) }
  if (state.mode === 'fibonacci') {
    config.n = clampInt(state.fibN, 50, 1, 200)
  } else if (state.gridBy === 'points') {
    config.n_az = clampInt(state.nAz, 10, 1, GRID_MAX_AZ)
    config.n_el = clampInt(state.nEl, 5, 2, GRID_MAX_EL)
  } else {
    config.az_step = clampInt(state.azStep, 30, 1, 360)
    config.el_step = clampInt(state.elStep, 30, 1, 360)
  }
  return { algorithm: state.algorithm, mode: state.mode, config }
}

/** Projections per simulation, counted the way the backend counts them. */
export function fraktalViewCount({ mode, config }: FraktalStudyConfig): number {
  if (mode === 'fibonacci') return config.n ?? 50
  if (config.n_az !== undefined && config.n_el !== undefined) {
    return config.n_az * (config.n_el - 2) + 2
  }
  let rings = 0
  for (let e = -90; e <= 90; e += config.el_step ?? 30) rings += 1
  let azimuths = 0
  for (let a = 0; a < 360; a += config.az_step ?? 30) azimuths += 1
  return azimuths * rings
}
