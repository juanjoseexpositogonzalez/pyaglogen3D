/**
 * FraktalConfigFields — the FRAKTAL configuration a batch study queues after
 * each simulation (#512): algorithm, projection sampling, the grid by angle
 * step or by number of points (#497), fibonacci n and image size. A
 * controlled, presentational fieldset; the parent owns the state and builds
 * the request with `buildFraktalStudyConfig`.
 */
import {
  buildFraktalStudyConfig,
  FRAKTAL_MAX_PROJECTIONS,
  fraktalViewCount,
  type FraktalFieldsState,
} from '@/lib/fraktalStudyConfig'
import { GRID_MAX_AZ, GRID_MAX_EL } from '@/lib/projection-grid'

interface Props {
  value: FraktalFieldsState
  onChange: (next: FraktalFieldsState) => void
}

const SELECT = 'h-8 w-full rounded border border-line-strong bg-surface px-2 text-sm'
const INPUT = 'h-8 w-full rounded border border-line-strong bg-surface px-2 text-sm'

export function FraktalConfigFields({ value, onChange }: Props) {
  const set = (patch: Partial<FraktalFieldsState>) => onChange({ ...value, ...patch })
  const views = fraktalViewCount(buildFraktalStudyConfig(value))

  const numberField = (id: string, label: string, key: keyof FraktalFieldsState, max: number) => (
    <label htmlFor={id} className="space-y-1 text-xs">
      <span>{label}</span>
      <input
        id={id}
        type="number"
        min={1}
        max={max}
        value={value[key]}
        onChange={(e) => set({ [key]: e.target.value } as Partial<FraktalFieldsState>)}
        className={INPUT}
      />
    </label>
  )

  return (
    <div className="grid grid-cols-2 gap-3">
      <label htmlFor="fk-algorithm" className="space-y-1 text-xs">
        <span>Algorithm</span>
        <select
          id="fk-algorithm"
          aria-label="FRAKTAL algorithm"
          value={value.algorithm}
          onChange={(e) => set({ algorithm: e.target.value as FraktalFieldsState['algorithm'] })}
          className={SELECT}
        >
          <option value="granulated_2012">Granulated 2012 (Lapuerta)</option>
          <option value="voxel_2018">Voxel 2018</option>
        </select>
      </label>
      <label htmlFor="fk-mode" className="space-y-1 text-xs">
        <span>Projection sampling</span>
        <select
          id="fk-mode"
          aria-label="FRAKTAL projection sampling"
          value={value.mode}
          onChange={(e) => set({ mode: e.target.value as FraktalFieldsState['mode'] })}
          className={SELECT}
        >
          <option value="grid">Grid (Az × El)</option>
          <option value="fibonacci">Fibonacci lattice (uniform)</option>
        </select>
      </label>
      {value.mode === 'grid' ? (
        <>
          <label htmlFor="fk-grid-by" className="col-span-2 space-y-1 text-xs">
            <span>Grid definition</span>
            <select
              id="fk-grid-by"
              aria-label="FRAKTAL grid definition"
              value={value.gridBy}
              onChange={(e) => set({ gridBy: e.target.value as FraktalFieldsState['gridBy'] })}
              className={SELECT}
            >
              <option value="steps">Angle step (az_step / el_step)</option>
              <option value="points">Number of points (n_az × n_el)</option>
            </select>
          </label>
          {value.gridBy === 'points' ? (
            <>
              {numberField('fk-n-az', 'Azimuth samples (n_az)', 'nAz', GRID_MAX_AZ)}
              {numberField('fk-n-el', 'Elevation samples (n_el)', 'nEl', GRID_MAX_EL)}
            </>
          ) : (
            <>
              {numberField('fk-az-step', 'Azimuth step (°)', 'azStep', 360)}
              {numberField('fk-el-step', 'Elevation step (°)', 'elStep', 360)}
            </>
          )}
        </>
      ) : (
        numberField('fk-fib-n', 'Directions (n)', 'fibN', 200)
      )}
      {numberField('fk-img-size', 'Image size (px)', 'imgSize', 2048)}
      {views > FRAKTAL_MAX_PROJECTIONS ? (
        <p role="alert" className="col-span-2 text-xs text-danger">
          {views} projections per simulation; the limit is {FRAKTAL_MAX_PROJECTIONS}.
        </p>
      ) : (
        <p className="hint col-span-2">{views} projections per simulation.</p>
      )}
    </div>
  )
}
