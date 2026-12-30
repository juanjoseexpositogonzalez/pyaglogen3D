import type { FraktalStudyConfig } from './fraktalStudyConfig'
import type { FractalEstimatorName } from './fractalEstimators'
/**
 * TypeScript types for pyAgloGen3D frontend.
 */

// Enums
export type SimulationAlgorithm = 'dla' | 'cca' | 'ballistic' | 'ballistic_cc' | 'tunable' | 'tunable_cc' | 'fracval' | 'gcca' | 'box_rfa' | 'limiting' | 'imported'
export type SimulationStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
export type FractalMethod = 'box_counting' | 'sandbox' | 'correlation' | 'lacunarity' | 'multifractal' | 'fraktal_granulated_2012' | 'fraktal_voxel_2018'
export type AnalysisStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
export type FraktalModel = 'granulated_2012' | 'voxel_2018'
export type FraktalSourceType = 'uploaded_image' | 'simulation_projection'
export type ColorMode = 'uniform' | 'order' | 'coordination' | 'distance' | 'depth'

// Project
export interface Project {
  id: string
  name: string
  description: string | null
  simulation_count: number
  analysis_count: number
  created_at: string
  updated_at: string
}

export interface ProjectDetail extends Project {
  recent_simulations: SimulationSummary[]
  recent_analyses: AnalysisSummary[]
}

export interface CreateProjectInput {
  name: string
  description?: string
}

// Simulation Parameter Types
export interface DlaParams {
  n_particles: number
  sticking_probability: number
  lattice_size: number
  seed_radius: number
  // #460: per-primary size distribution in nm (S4/S5).
  primary_size?: CompleteDistributionValue
  // Sintering parameters (optional)
  sintering_coeff?: number
  sintering_type?: SinteringDistributionType
  sintering_min?: number
  sintering_max?: number
  sintering_std?: number
}

export interface CcaParams {
  // #460: per-primary size distribution in nm (S4/S5).
  primary_size?: CompleteDistributionValue
  n_particles: number
  sticking_probability: number
  particle_radius: number
  box_size: number
  // Sintering parameters (optional)
  sintering_coeff?: number
  sintering_type?: SinteringDistributionType
  sintering_min?: number
  sintering_max?: number
  sintering_std?: number
}

export interface BallisticParams {
  // #460: per-primary size distribution in nm (S4/S5).
  primary_size?: CompleteDistributionValue
  n_particles: number
  sticking_probability: number
  particle_radius: number
  // Sintering parameters (optional)
  sintering_coeff?: number
  sintering_type?: SinteringDistributionType
  sintering_min?: number
  sintering_max?: number
  sintering_std?: number
}

export interface TunableParams {
  // #460: per-primary size distribution in nm (S4/S5).
  primary_size?: CompleteDistributionValue
  n_particles: number
  target_df: number
  target_kf: number
  radius_min?: number
  radius_max?: number
  // Sintering parameters (optional)
  sintering_coeff?: number
  sintering_type?: SinteringDistributionType
  sintering_min?: number
  sintering_max?: number
  sintering_std?: number
}

// Distribution value types for parametric dpo / target_kf (PYA-15)
export type DistributionMode = 'fixed' | 'normal' | 'uniform'
/**
 * One distribution entry as the form holds it.
 *
 * A numeric field is `null` when its box is **empty**, and that is not the same as
 * `0`: clearing a field used to store a zero, so the screen then reported a range
 * error for a number the reader never typed (#243). `null` never reaches the API —
 * `distributionValueError` refuses it first — it only says "there is nothing here".
 */
export type DistributionValue =
  | { mode: 'fixed'; value: number | null }
  | { mode: 'normal'; mean: number | null; std: number | null }
  | { mode: 'uniform'; min: number | null; max: number | null }

/**
 * A distribution whose every box holds a number, because the API's shapes have no
 * "missing number". The form's own state is the wider `DistributionValue`; this is
 * what a payload may carry, and `isComplete` is the gate between them (#243).
 */
export type CompleteDistributionValue =
  | { mode: 'fixed'; value: number }
  | { mode: 'normal'; mean: number; std: number }
  | { mode: 'uniform'; min: number; max: number }

export interface TunableCcParams extends TunableParams {
  seed_cluster_size?: number
  max_rotation_attempts?: number
  seed_type?: 'monomers' | 'dimers' | 'trimers'
  // Distribution configs for parametric values (PYA-15). Complete on purpose: the
  // type is the gate that keeps a `null` from an empty box out of a payload.
  dpo_distribution?: CompleteDistributionValue
  target_kf_distribution?: CompleteDistributionValue
  // #517: Df as a distribution, same shape and validation as kf (range 1.0–3.0).
  target_df_distribution?: CompleteDistributionValue
  // #460: per-primary size distribution in nm (the form's only size surface;
  // the per-run dpo_distribution stays accepted for API/parametric-study
  // compatibility but is no longer written by the form).
  primary_size?: CompleteDistributionValue
}

export type GccaSplitStrategy = 'symmetric' | 'particle_cluster' | 'stochastic'

export interface GccaParams {
  // #460: per-primary size distribution in nm (S4/S5).
  primary_size?: CompleteDistributionValue
  n_particles: number
  target_df: number
  target_kf: number
  radius_min?: number
  radius_max?: number
  split_strategy: GccaSplitStrategy
  stochastic_mean_ratio?: number  // Used when split_strategy = 'stochastic'
  stochastic_std_ratio?: number   // Used when split_strategy = 'stochastic'
  max_placement_attempts?: number
}

export type BoxRfaConnectivityMethod = 'random_walk' | 'nearest_neighbor'

export interface BoxRfaParams {
  target_df: number                // Target fractal dimension (1.0-3.0)
  n_levels: number                 // Refinement levels (4-10)
  n_particles?: number             // Target particle count (optional, derived from n_levels if not set)
  connectivity_method: BoxRfaConnectivityMethod
}

export type LimitingGeometryType = 'chain' | 'plane' | 'sphere'
export type ChainConfig = 'lineal' | 'cruz2d' | 'asterisco' | 'cruz3d'
export type PlaneConfig = 'plano' | 'dobleplano' | 'tripleplano'
export type SphereConfig = 'cuboctaedro'
export type PackingType = 'HC' | 'CS' | 'CCC'
export type SinteringDistributionType = 'fixed' | 'uniform' | 'normal'

// Sintering parameters
export interface SinteringParams {
  sintering_coeff: number       // 0.5-1.0, where 1.0 = no sintering
  sintering_type: SinteringDistributionType  // Distribution type
  sintering_min?: number        // Min for uniform distribution (default: 0.85)
  sintering_max?: number        // Max for uniform distribution (default: 0.95)
  sintering_std?: number        // Std dev for normal distribution (default: 0.05)
}

export interface LimitingParams {
  n_particles: number
  geometry_type: LimitingGeometryType
  configuration_type: ChainConfig | PlaneConfig | SphereConfig
  packing: PackingType
  layers?: number
  /** v2 schema (new writes): primary particle diameter (dpo) in nm. */
  primary_particle_diameter_nm?: number
  /** v1 legacy schema (reads only): resolve via getScaleFactorNm() helper. */
  primary_particle_radius_nm?: number
  sintering_coeff?: number
}

export interface FracvalParams {
  n_particles: number
  target_df: number
  target_kf: number
  geometric_mean: number
  geometric_std: number
  max_placement_attempts?: number
}

export interface ImportedParams {
  original_filename: string
  n_particles?: number      // Set by server after parsing
  radius_min?: number       // Set by server after parsing
  radius_max?: number       // Set by server after parsing
  source?: 'csv_import'     // Set by server
}

export type SimulationParams = DlaParams | CcaParams | BallisticParams | TunableParams | TunableCcParams | FracvalParams | GccaParams | BoxRfaParams | LimitingParams | ImportedParams

// Simulation
export interface SimulationSummary {
  id: string
  algorithm: SimulationAlgorithm
  status: SimulationStatus
  created_at: string
}

export interface Simulation {
  id: string
  project: string
  /**
   * User-assigned display name. Optional on the wire because legacy records
   * may not have it, but the backend auto-generates one on create when left
   * blank (see `generate_simulation_name()` in the API serializer).
   */
  name?: string
  algorithm: SimulationAlgorithm
  status: SimulationStatus
  parameters: SimulationParams
  seed: number
  metrics: SimulationMetrics | null
  execution_time_ms: number | null
  created_at: string
  completed_at: string | null
  error_message?: string
}

/**
 * The metrics a LIST row carries (#397): the backend projects the stored
 * blob down to the scalars the documented list schema publishes, so the
 * O(N) members (`rg_evolution`, `coordination.per_particle`, `merge_trace`)
 * exist only on the DETAIL payload. This type is what `simulationsApi.list`
 * returns; a consumer that needs the full metrics must go through
 * `simulationsApi.get`.
 */
export interface SimulationListItem extends Omit<Simulation, 'metrics'> {
  metrics: Pick<
    SimulationMetrics,
    'fractal_dimension' | 'prefactor' | 'radius_of_gyration'
  > | null
}

// Optical properties from T-Matrix or DDA calculation
export interface OpticalResults {
  method: string  // 'tmatrix' or 'dda'
  wavelength: number
  refractive_index: { n: number; k: number }
  medium_index?: number
  c_ext: number  // Extinction cross-section (nm²)
  c_sca: number  // Scattering cross-section (nm²)
  c_abs: number  // Absorption cross-section (nm²)
  q_ext: number  // Extinction efficiency
  q_sca: number  // Scattering efficiency
  q_abs: number  // Absorption efficiency
  asymmetry_g: number  // Asymmetry parameter
  single_scatter_albedo: number  // ω = Csca/Cext
  geometric_cross_section?: number  // Geometric cross-section (nm²)
  execution_time_ms?: number
}

export interface SimulationMetrics {
  // Df/kf can be null for imported agglomerates where computation was skipped
  // (e.g. N < 50 particles → box-counting disabled — see backend
  // `compute_import_metrics` in apps/simulations/tasks.py). The Rg-law path
  // used by native algorithms always returns a number. `prefactor` is
  // additionally absent from imported-metrics payloads (hence optional).
  fractal_dimension: number | null
  fractal_dimension_std: number | null
  prefactor?: number
  radius_of_gyration: number
  porosity: number
  /*
    #186 (round-1 row JD-A-005 of ledger 4771ef48): `metrics` is a JSONField,
    not a schema — a required, non-nullable `coordination` blesses the exact
    bare dereference this issue fixes and lets the compiler approve the
    next `metrics.coordination.mean` written anywhere. Optional AND
    nullable: absent on hand-seeded or non-engine rows, and its members
    can be anything the JSON accepted. Consumers read defensively
    (see the detail page's coordinationNumber).
  */
  coordination?: {
    mean: number
    std: number
    // Added by coordination-export-and-histogram — absent on legacy sims
    per_particle?: Array<{ particle_id: number; n_contacts: number; contact_neighbors: number[] }>
    distribution?: Record<string, number>
    threshold_strategy?: string
    tolerance?: number
  } | null
  // Absent from imported-metrics payloads; optional on the wire.
  rg_evolution?: number[]
  /**
   * Particle count of each `rg_evolution` point, same length and order (#275).
   *
   * For the algorithms that record a merge — tunable, tunable_cc, fracval, gcca,
   * cca, dla, ballistic, ballistic_cc — these jump and repeat, because the count
   * after merge `i` is not `i`. Three producers do not fit that description and are
   * absent or regular on purpose: `box_rfa` ships no counts at all (its points are
   * refinement levels sized in boxes, not particles), the analytic limiting cases
   * ship a regular stride, and imports and records written before #275 ship nothing.
   *
   * When present and non-empty it has one entry per `rg_evolution` point. A reader
   * that needs the scaling axis must handle its absence out loud instead of
   * rebuilding it from the array length.
   */
  rg_evolution_n?: number[]
  // Inertia tensor analysis
  anisotropy: number
  asphericity: number
  acylindricity: number
  principal_moments: [number, number, number]
  principal_axes: [[number, number, number], [number, number, number], [number, number, number]]
  /*
    #460 S3: what the run introduced (input) vs what it generated
    (realized), per sampled parameter. Written by the worker only when the
    run carried a `primary_size` distribution; absent on legacy runs and on
    runs from wheels predating #460. A JSONField, not a schema (#186
    lesson): optional AND nullable, members read defensively.
  */
  distribution_audit?: {
    primary_size?: {
      input_nm?: Record<string, unknown> | null
      center_nm?: number | null
      realized_nm?: { min?: number | null; max?: number | null; mean?: number | null } | null
    } | null
    engine_specs?: Record<string, Record<string, unknown> | null> | null
  } | null
  // Optional diagnostic notes (e.g. why a metric wasn't computed).
  notes?: Record<string, string>
  // Optical properties (optional, computed separately)
  optical?: OpticalResults
  // Box-counting analysis (optional)
  box_counting?: BoxCountingResult
}

export interface CreateSimulationInput {
  name?: string
  algorithm: SimulationAlgorithm
  parameters: SimulationParams
  seed?: number
  csv_data?: string  // Base64-encoded CSV data (for 'imported' algorithm)
}

export interface CreateImportedSimulationInput extends Omit<CreateSimulationInput, 'parameters'> {
  algorithm: 'imported'
  parameters: ImportedParams
  csv_data: string  // Base64-encoded CSV data
}

// Image Analysis
export interface AnalysisSummary {
  id: string
  method: FractalMethod
  status: AnalysisStatus
  created_at: string
}

export interface ImageAnalysis {
  id: string
  project: string
  original_image_path: string
  processed_image_path: string | null
  method: FractalMethod
  status: AnalysisStatus
  preprocessing_params: PreprocessingParams
  method_params: BoxCountingParams | MultifractalParams
  results: BoxCountingResults | MultifractalResults | null
  execution_time_ms: number | null
  created_at: string
  completed_at: string | null
  error_message?: string
}

export interface PreprocessingParams {
  threshold_method: 'otsu' | 'manual'
  threshold_value?: number
  invert: boolean
  remove_small_objects: number
  fill_holes: boolean
  gaussian_blur_sigma: number
}

export interface BoxCountingParams {
  min_box_size: number
  max_box_size: number
  num_scales: number
}

export interface MultifractalParams {
  q_values: number[]
  min_box_size: number
  max_box_size: number
  num_scales: number
}

export interface BoxCountingResults {
  fractal_dimension: number
  r_squared: number
  std_error: number
  confidence_interval_95: [number, number]
  log_sizes: number[]
  log_counts: number[]
  residuals: number[]
}

export interface MultifractalResults {
  q_values: number[]
  dq_spectrum: number[]
  tau_q: number[]
  alpha: number[]
  f_alpha: number[]
  spectrum_width: number
  asymmetry: number
}

// Pagination
export interface PaginatedResponse<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

// Geometry data for 3D viewer
export interface GeometryData {
  coordinates: number[][]  // [x, y, z][]
  radii: number[]
}

// Neighbor graph data for topology visualization
export interface NeighborGraphNode {
  id: number  // 1-based particle ID (depositional order)
  x: number
  y: number
  z: number
  radius: number
  coordination: number
  distance_from_cdg: number
}

export interface NeighborGraphEdge {
  source: number  // 1-based particle ID
  target: number  // 1-based particle ID
}

export interface NeighborGraphStats {
  n_particles: number
  n_edges: number
  avg_coordination: number
  max_coordination: number
  min_coordination: number
  is_connected: boolean
}

export interface NeighborGraphData {
  nodes: NeighborGraphNode[]
  edges: NeighborGraphEdge[]
  stats: NeighborGraphStats
}

// Parametric Study (Batch Simulations)
export interface ParametricStudy {
  id: string
  project: string
  name: string
  description: string
  base_algorithm: SimulationAlgorithm
  base_parameters: Record<string, unknown>
  parameter_grid: Record<string, unknown[]>
  seeds_per_combination: number
  /**
   * Declared sintering for the study. The backend has always serialised this
   * (`ParametricStudySerializer`), but the client type never declared it, so
   * a list could not tell which studies declared sintering at all.
   *
   * `unknown` on purpose: it is stored JSON, and the shape of old rows is not
   * guaranteed by anything.
   */
  sintering_config?: unknown
  /**
   * Settings that decide what a study measures. The backend has always
   * stored them; the client type did not declare them, so a relaunch that
   * copied the study silently dropped them, producing something that is
   * not comparable with the original it replaces.
   */
  include_box_counting?: boolean
  box_counting_params?: BatchBoxCountingParams
  /** #510: estimators computed after each simulation; `[]` runs none. */
  fractal_estimators?: FractalEstimatorName[]
  /** #512: FRAKTAL queued after each simulation, or null for none. */
  fraktal_config?: FraktalStudyConfig | null
  include_limiting_cases?: boolean
  limiting_cases_config?: Record<string, unknown>
  status: SimulationStatus
  total_simulations: number
  completed_simulations: number
  created_at: string
  completed_at: string | null
}

export interface BatchBoxCountingParams {
  points_per_sphere?: number
  precision?: number
  /** Windowed dual-estimator flag (R1) — request body > study params > absent. */
  windowed?: boolean
}

export interface CreateParametricStudyInput {
  name: string
  description?: string
  base_algorithm: SimulationAlgorithm
  base_parameters: Record<string, unknown>
  parameter_grid: Record<string, unknown[]>
  seeds_per_combination?: number
  include_box_counting?: boolean
  box_counting_params?: BatchBoxCountingParams
  /** #510: estimators computed after each simulation; `[]` runs none. */
  fractal_estimators?: FractalEstimatorName[]
  /** #512: FRAKTAL queued after each simulation, or null for none. */
  fraktal_config?: FraktalStudyConfig | null
  include_limiting_cases?: boolean
  limiting_cases_config?: Record<string, unknown>
  sintering_config?: unknown
}

export type BoxCountingWindowSource = 'legacy' | 'r5' | 'all_levels'

export interface BoxCountingResult {
  dimension: number
  r_squared: number
  std_error: number
  confidence_interval?: [number, number]
  log_scales?: number[]
  log_values?: number[]
  execution_time_ms?: number
  /**
   * Applied engine fit window, absent from historical rows. `null` when the fit
   * had fewer than three effective levels - the common case, not an edge - so
   * consumers must not index it without checking.
   */
  fit_window?: [number, number] | null
  /** Origin of the applied engine fit window, absent from historical rows. */
  window_source?: BoxCountingWindowSource
}

// Windowed box-counting block (R2 — current rows have 13 keys; historical rows may omit audit fields).
export type WindowedBlockStatus = 'ok' | 'insufficient_levels' | 'error'

export interface WindowedBlock {
  dimension: number | null
  r_squared: number | null
  std_error: number | null
  confidence_interval: [number, number] | null
  log_scales: number[] | null
  log_values: number[] | null
  /** Backend always emits a number (0 for non-ok statuses) — never null
   *  (F6g, JD-B-008). */
  execution_time_ms: number
  parameters: Record<string, unknown>
  status: WindowedBlockStatus
  /** Applied engine fit window, absent from historical windowed blocks. */
  fit_window?: [number, number] | null
  /** Requested [s, e] retained for historical compatibility. */
  fit_window_used: [number, number] | null
  /** Requested [s, e], absent from historical rows; null for non-ok statuses. */
  requested_window?: [number, number] | null
  /** String only when status === 'error'; null otherwise. */
  error_message: string | null
}

export interface ParametricStudyResult {
  simulation_id: string
  status: SimulationStatus
  partial?: boolean
  parameters: Record<string, unknown>
  seed: number
  execution_time_ms: number | null
  fractal_dimension?: number
  fractal_dimension_std?: number
  prefactor?: number
  radius_of_gyration?: number
  porosity?: number
  coordination_mean?: number
  coordination_std?: number
  anisotropy?: number
  asphericity?: number
  acylindricity?: number
  box_counting?: BoxCountingResult
  /** Windowed block (R4) — present only after a windowed run. */
  box_counting_windowed?: WindowedBlock
  /** box_counting_windowed.dimension − box_counting.dimension, only when the
   *  windowed block exists AND its status is 'ok' (R4). */
  bc_delta?: number
}

export interface ParametricStudyResults {
  study_id: string
  name: string
  description: string
  base_algorithm: SimulationAlgorithm
  base_parameters: Record<string, unknown>
  parameter_grid: Record<string, unknown[]>
  status: string
  progress: {
    total: number
    completed: number
    failed: number
    running: number
    partial?: number
  }
  results: ParametricStudyResult[]
}

// --- Batch box-counting: async job + per-config estimator distributions ---
// (change batch-windowed-box-counting: R3/R4/R5; design D5/D7)

/** Canonical async job status payload (R3, design D5). */
export interface BoxCountingJobStatus {
  /**
   * `cancelled` is a CLIENT-side terminal state (#379): it never rides the
   * wire. The poller synthesizes it when the retired id answers 404 — the
   * backend's ownership gate fails closed after the cancel's cleanup, and
   * a 404 after a cancel is the confirmation, not an error to retry.
   */
  status: 'processing' | 'done' | 'failed' | 'cancelled'
  progress: number
  current: number
  total: number
  /** Present only on status === 'failed'. */
  error?: string
}

/** Response of POST .../run-box-counting/cancel/ (#379): the retired id. */
export interface BoxCountingCancelResponse {
  status: 'cancelled'
  task_id: string
}

/** Sync response of POST .../run-box-counting/ (R3.1, ≤30 work set). */
export interface BatchBoxCountingSyncResponse {
  status: string
  message: string
  results: {
    total: number
    processed: number
    skipped: number
    failed: number
    errors: Array<{ simulation_id: string; error: string }>
  }
}

/** 202 Accepted response when the work set exceeds the async boundary (R3.2). */
export interface BatchBoxCountingAcceptedResponse {
  task_id: string
  total: number
}

/** runBoxCounting may return either shape — discriminate with `'task_id' in result`. */
export type BatchBoxCountingRunResponse =
  | BatchBoxCountingSyncResponse
  | BatchBoxCountingAcceptedResponse

/** Descriptive stats + raw values for one estimator over one config (R5). */
export interface StudyEstimatorStats {
  n: number
  mean: number | null
  median: number | null
  q1: number | null
  q3: number | null
  min: number | null
  max: number | null
  /** Raw values — the histogram is computed CLIENT-side (sturgesBuckets). */
  values: number[]
  /** Windowed refusals (status "insufficient_levels"), 0 for rg/bc_legacy. */
  insufficient_levels: number
  /** Windowed errors (status "error"), 0 for rg/bc_legacy. */
  errors: number
}

export interface StudyFractalAnalysisConfig {
  config: Record<string, unknown> & {
    partial_count?: number
    partial_simulation_ids?: string[]
  }
  estimators: {
    rg: StudyEstimatorStats
    bc_legacy: StudyEstimatorStats
    bc_windowed: StudyEstimatorStats
  } & Partial<Record<StoredEstimatorKey, StudyEstimatorStats>>
}

/**
 * #511: the stored fractal estimators the summary adds — each key appears
 * only when some completed simulation of the study stores that estimator.
 */
export type StoredEstimatorKey =
  | 'ph0'
  | 'ahlfors_Q'
  | 'ahlfors_regularity_ratio'
  | 'correlation'
  | 'sandbox'
  | 'lacunarity_mean'
  // #512: FRAKTAL medians (Df, kf) of each simulation's latest batch.
  | 'fraktal_df'
  | 'fraktal_kf'

/** GET .../run-fractal-estimators/status/ (#511): the BC payload plus the run id. */
export interface FractalEstimatorsJobStatus extends BoxCountingJobStatus {
  task_id?: string
  processed?: number
  skipped?: number
  failed?: number
}

/** GET .../fractal-analysis/ envelope (R5). Distinct from FraktalAnalysisSummary. */
export interface StudyFractalAnalysisSummary {
  study_id: string
  configs: StudyFractalAnalysisConfig[]
}

// FRAKTAL Analysis Types
export interface FraktalAnalysisSummary {
  id: string
  model: FraktalModel
  source_type: FraktalSourceType
  status: AnalysisStatus
  created_at: string
}

export interface FraktalAnalysis {
  id: string
  project: string
  source_type: FraktalSourceType
  original_filename: string
  original_content_type: string
  simulation_id: string | null
  projection_params: ProjectionParams | null
  model: FraktalModel
  npix: number
  dpo: number | null
  delta: number
  correction_3d: boolean
  pixel_min: number
  pixel_max: number
  npo_limit: number
  escala: number
  m_exponent: number
  auto_calibrate: boolean
  results: FraktalResults | null
  status: AnalysisStatus
  execution_time_ms: number | null
  engine_version: string
  error_message: string
  created_at: string
  started_at: string | null
  completed_at: string | null
}

export interface ProjectionParams {
  azimuth: number
  elevation: number
  resolution: number
}

export interface CalibrationAttempt {
  dpo: number
  npo: number
  npo_ratio: number
  npo_aligned: boolean
}

export interface FraktalResults {
  rg: number               // Radius of gyration (nm)
  ap: number               // Projected area (nm²)
  df: number               // Fractal dimension
  npo: number              // Number of primary particles (calculated)
  npo_visual: number       // Number of primary particles (estimated from image)
  kf: number               // Prefactor
  zf: number               // Overlap exponent
  jf: number | null        // Coordination index (granulated_2012 only)
  volume: number           // Volume (nm³)
  mass: number             // Mass (fg)
  surface_area: number     // Surface area (nm²)
  status: string           // Analysis status message
  model: string            // Model used
  npo_ratio: number        // Ratio of calculated/visual npo (1.0 = match)
  npo_aligned: boolean     // Whether npo values are aligned (within 2x)
  dpo_estimated: number    // Estimated dpo from visual analysis (nm)
  // Auto-calibration results
  calibration_attempts?: CalibrationAttempt[]  // Array of tried dpo values
  best_dpo?: number        // Optimal dpo found by auto-calibration
}

export interface Granulated2012Params {
  npix: number
  dpo: number
  delta: number
  correction_3d: boolean
  pixel_min: number
  pixel_max: number
  npo_limit: number
  escala: number
}

export interface Voxel2018Params {
  npix: number
  escala: number
  correction_3d: boolean
  pixel_min: number
  pixel_max: number
  m_exponent: number
}

export interface CreateFraktalFromImageInput {
  name?: string
  source_type: 'uploaded_image'
  image: string  // base64 encoded
  original_filename: string
  original_content_type: string
  model: FraktalModel
  npix: number
  dpo?: number
  delta?: number
  correction_3d?: boolean
  pixel_min?: number
  pixel_max?: number
  npo_limit?: number
  escala?: number
  m_exponent?: number
  auto_calibrate?: boolean
}

export interface CreateFraktalFromSimulationInput {
  name?: string
  source_type: 'simulation_projection'
  simulation_id: string
  projection_params: ProjectionParams
  model: FraktalModel
  npix: number
  dpo?: number
  delta?: number
  correction_3d?: boolean
  pixel_min?: number
  pixel_max?: number
  npo_limit?: number
  escala?: number
  m_exponent?: number
  auto_calibrate?: boolean
}

export type CreateFraktalInput = CreateFraktalFromImageInput | CreateFraktalFromSimulationInput

// 3D Box-Counting Analysis Results
export interface BoxCounting3DResult {
  dimension: number
  r_squared: number
  std_error: number
  confidence_interval: [number, number]
  log_scales: number[]
  log_values: number[]
  residuals: number[]
  /** Start index within the returned, post-truncation log arrays. */
  linear_region_start: number
  /** Pre-truncation effective level count; maps fit_window onto returned arrays. */
  effective_levels?: number
  execution_time_ms: number
  /**
   * Applied engine fit window, absent from responses saved before issue #351.
   * `null` when the fit had fewer than three effective levels: the direct
   * endpoint publishes `null`, so this must not be typed as always present.
   */
  fit_window?: [number, number] | null
  /** Origin of the applied engine fit window, absent from older responses. */
  window_source?: BoxCountingWindowSource
}

// Project Sharing
export type SharePermission = 'view' | 'edit' | 'admin'

export interface ShareUser {
  id: string
  email: string
  first_name: string
  last_name: string
  avatar_url: string | null
}

export interface ProjectShare {
  id: string
  user: ShareUser
  permission: SharePermission
  invited_by: ShareUser
  created_at: string
  accepted_at: string | null
}

export interface ShareInvitation {
  id: string
  email: string
  permission: SharePermission
  invited_by: ShareUser
  created_at: string
  expires_at: string
}

export interface ProjectSharingData {
  collaborators: ProjectShare[]
  pending_invitations: ShareInvitation[]
}
