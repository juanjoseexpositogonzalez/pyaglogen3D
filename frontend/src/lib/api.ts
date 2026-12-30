/**
 * API client for pyAgloGen3D backend.
 */
import type {
  Project,
  ProjectDetail,
  CreateProjectInput,
  Simulation,
  SimulationListItem,
  CreateSimulationInput,
  ImageAnalysis,
  PaginatedResponse,
  GeometryData,
  NeighborGraphData,
  FraktalAnalysis,
  CreateFraktalInput,
  ParametricStudy,
  CreateParametricStudyInput,
  ParametricStudyResults,
  BoxCounting3DResult,
  BoxCountingJobStatus,
  BoxCountingCancelResponse,
  BatchBoxCountingRunResponse,
  StudyFractalAnalysisSummary,
  FractalEstimatorsJobStatus,
  AnalysisStatus,
} from './types'
import type { FractalEstimatorName } from './fractalEstimators'
import { tokenStorage } from './token-storage'
import { authApi } from './auth-api'

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1'

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public details?: Record<string, string[]>
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

/**
 * Get authorization headers if authenticated.
 */
function getAuthHeaders(): Record<string, string> {
  const accessToken = tokenStorage.getAccessToken()
  if (accessToken) {
    return { Authorization: `Bearer ${accessToken}` }
  }
  return {}
}

/**
 * Try to refresh the access token.
 *
 * Returns whether the caller may retry its request. It deliberately says
 * nothing about whether the session is over: that verdict belongs to
 * `auth-api`, which can tell a credential the server rejected from a
 * collision, an outage or a network blip. Collapsing every error into "log
 * the user out" here is what turned our own concurrency into lost sessions.
 */
async function tryRefreshToken(): Promise<boolean> {
  try {
    await authApi.refreshToken()
    return true
  } catch {
    return false
  }
}

async function request<T>(
  endpoint: string,
  options: RequestInit = {},
  retryOnAuth = true
): Promise<T> {
  const url = `${API_BASE}${endpoint}`

  const res = await fetch(url, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...getAuthHeaders(),
      ...options.headers,
    },
  })

  // Handle 401 Unauthorized - try to refresh token
  if (res.status === 401 && retryOnAuth && tokenStorage.hasRefreshToken()) {
    const refreshed = await tryRefreshToken()
    if (refreshed) {
      // Retry the request with new token
      return request<T>(endpoint, options, false)
    }
    // Whether the session is over was already decided, and signalled, by
    // `auth-api`. Ending it again here would expel the user on an outage.
  }

  if (!res.ok) {
    const error = (await res.json().catch(() => ({}))) as {
      message?: string
      detail?: string
      details?: Record<string, string[]>
      [field: string]: unknown
    }
    // DRF reports a refused payload as `{field: ["message", ...]}`: no
    // `message`, no `detail`, no `details`. Reading only those three threw the
    // field name away and left every validation error as `Request failed: 400`,
    // so a caller could not say which field to fix (#115, point 6).
    const fieldErrors = Object.fromEntries(
      Object.entries(error)
        .filter(([, value]) => Array.isArray(value))
        .map(([field, value]) => [field, value as string[]])
    )
    const details =
      error.details ?? (Object.keys(fieldErrors).length > 0 ? fieldErrors : undefined)
    // Django's own views answer a refusal as `{"error": "User not found."}` — the
    // admin user endpoints among them — and this chain used to drop that key, so the
    // reader got `Request failed: 404` where the server had said exactly what
    // happened and what to do next (refresh: the row is stale) (#265).
    const serverMessage =
      error.message ||
      error.detail ||
      (typeof error.error === 'string' ? error.error : '')
    throw new ApiError(
      serverMessage || `Request failed: ${res.status}`,
      res.status,
      details
    )
  }

  // Handle 204 No Content
  if (res.status === 204) {
    return undefined as T
  }

  return res.json()
}

/**
 * Make an authenticated fetch request (for blob responses).
 */
async function authFetch(
  url: string,
  options: RequestInit = {},
  retryOnAuth = true
): Promise<Response> {
  const res = await fetch(url, {
    ...options,
    headers: {
      ...getAuthHeaders(),
      ...options.headers,
    },
  })

  // Handle 401 Unauthorized - try to refresh token
  if (res.status === 401 && retryOnAuth && tokenStorage.hasRefreshToken()) {
    const refreshed = await tryRefreshToken()
    if (refreshed) {
      return authFetch(url, options, false)
    }
    // Same as above: the session verdict is not this layer's to make. This
    // second handler is easy to miss, and missing it leaves the defect
    // reachable by every request that goes through `authFetch`.
  }

  return res
}

// -----------------------------------------------------------------------------
// Projections export — types + polling helper (shared by simulationsApi.exportProjections)
// -----------------------------------------------------------------------------

/**
 * Payload accepted by the ``projection/batch/`` endpoint under the new
 * mode-aware contract. ``mode`` is optional — omitting it (or passing
 * ``"legacy"``) preserves the pre-change behavior byte-for-byte (R3).
 */
export interface ExportProjectionsPayload {
  mode?: 'legacy' | 'grid' | 'fibonacci'

  // Grid mode — either the count form (n_az/n_el, R1 pole-dedup) or the
  // angle-step form (az_step/el_step), never both (#497).
  n_az?: number
  n_el?: number
  az_step?: number
  el_step?: number

  // Fibonacci mode
  n?: number

  // Shared knobs (grid + fibonacci)
  img_size?: number

  // Legacy mode (all existing fields preserved — see R3)
  azimuth_start?: number
  azimuth_end?: number
  azimuth_step?: number
  elevation_start?: number
  elevation_end?: number
  elevation_step?: number
  format?: 'png' | 'svg'
}

export interface ExportProjectionsOptions {
  onProgress?: (progress: number, current: number, total: number) => void
  /** Poll interval for the async path, in ms. Default: 1000 (1 Hz). */
  pollIntervalMs?: number
  /** Total wait budget before giving up, in ms. Default: 30 * 60 * 1000. */
  maxWaitMs?: number
}

interface ProjectionsStatusProcessing {
  status: 'processing'
  progress?: number
  current?: number
  total?: number
}

interface ProjectionsStatusDone {
  status: 'done'
  download_url: string
}

interface ProjectionsStatusFailed {
  status: 'failed'
  error?: string
}

type ProjectionsStatusResponse =
  | ProjectionsStatusProcessing
  | ProjectionsStatusDone
  | ProjectionsStatusFailed

/**
 * Resolve a backend-returned download URL (e.g.
 * ``"/api/v1/projections-status/xyz/download/"``) against the API base.
 * The backend emits absolute-from-root paths, but ``API_BASE`` may be any
 * origin — strip the ``/api/v1`` prefix and re-prepend ``API_BASE`` so the
 * request targets the same host the client was talking to all along.
 */
function resolveDownloadUrl(downloadUrl: string): string {
  if (/^https?:\/\//i.test(downloadUrl)) {
    return downloadUrl
  }
  // Backend paths all start with "/api/v1/..."; API_BASE already ends with
  // "/api/v1" (or whatever the deployment maps it to). Concatenate the tail
  // after that common prefix.
  const prefix = '/api/v1'
  if (downloadUrl.startsWith(prefix)) {
    return `${API_BASE}${downloadUrl.slice(prefix.length)}`
  }
  return `${API_BASE}${downloadUrl.startsWith('/') ? '' : '/'}${downloadUrl}`
}

async function pollProjectionsUntilDone(
  jobId: string,
  onProgress?: (progress: number, current: number, total: number) => void,
  pollIntervalMs = 1000,
  maxWaitMs = 30 * 60 * 1000
): Promise<Blob> {
  const startedAt = Date.now()
  const statusUrl = `${API_BASE}/projections-status/${jobId}/`

  while (Date.now() - startedAt < maxWaitMs) {
    const statusRes = await authFetch(statusUrl)
    if (!statusRes.ok) {
      throw new ApiError(
        `Projection status check failed (HTTP ${statusRes.status})`,
        statusRes.status
      )
    }

    const body = (await statusRes.json().catch(() => ({}))) as
      | ProjectionsStatusResponse
      | Record<string, never>

    if (body && 'status' in body && body.status === 'done') {
      const downloadUrl = resolveDownloadUrl(body.download_url)
      const dl = await authFetch(downloadUrl)
      if (!dl.ok) {
        throw new ApiError(
          `Projection download failed (HTTP ${dl.status})`,
          dl.status
        )
      }
      return dl.blob()
    }

    if (body && 'status' in body && body.status === 'failed') {
      throw new ApiError(
        body.error || 'Projection generation failed',
        500
      )
    }

    if (body && 'status' in body && body.status === 'processing' && onProgress) {
      onProgress(
        typeof body.progress === 'number' ? body.progress : 0,
        typeof body.current === 'number' ? body.current : 0,
        typeof body.total === 'number' ? body.total : 0
      )
    }

    await new Promise((resolve) => setTimeout(resolve, pollIntervalMs))
  }

  throw new ApiError(
    'Projection export timed out (> 30 minutes without completion)',
    408
  )
}

// Projects API
export const projectsApi = {
  list: () => request<PaginatedResponse<Project>>('/projects/'),

  get: (id: string) => request<ProjectDetail>(`/projects/${id}/`),

  create: (data: CreateProjectInput) =>
    request<Project>('/projects/', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  update: (id: string, data: Partial<CreateProjectInput>) =>
    request<Project>(`/projects/${id}/`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  delete: (id: string) =>
    request<void>(`/projects/${id}/`, { method: 'DELETE' }),
}

// Simulations API
/**
 * #486 — PH₀ and Ahlfors estimators computed on demand for one simulation.
 *
 * Each estimator answers for itself: `measured: false` carries the engine's
 * own sentence in `error`, because with the §7 defaults PH₀ needs around 200
 * primaries and Ahlfors around 300 — below that, "no measurement, and here
 * is why" IS the result.
 */
export interface Ph0EstimatorResult {
  measured: boolean
  dimension: number | null
  dimension_stderr: number | null
  r2: number | null
  warnings: string[]
  error: string | null
}

export interface AhlforsEstimatorResult {
  measured: boolean
  Q: number | null
  slope_mean: number | null
  slope_std: number | null
  c: number | null
  C: number | null
  /** The number that decides whether to trust the PH₀ estimate. */
  regularity_ratio: number | null
  n_centers_dropped: number | null
  warnings: string[]
  error: string | null
}

export interface FractalEstimatorParameters {
  m_min: number
  max_fraction: number
  min_count: number
  r_max_factor: number
}

export interface FractalEstimatorsResult {
  ph0: Ph0EstimatorResult
  ahlfors: AhlforsEstimatorResult
  parameters: FractalEstimatorParameters
  /** False once any parameter leaves the §7 values — the UI must say so. */
  defaults: boolean
  n_centers: number
}

export const simulationsApi = {
  list: (projectId: string, params?: Record<string, string>) => {
    const query = params ? `?${new URLSearchParams(params).toString()}` : ''
    // LIST rows carry the scalar metrics projection (#397); the O(N)
    // members exist only on the DETAIL payload (simulationsApi.get).
    return request<PaginatedResponse<SimulationListItem>>(
      `/projects/${projectId}/simulations/${query}`
    )
  },

  /**
   * Ask the list by a backend-generated link's raw query string (#190).
   *
   * `next`/`previous` from a paginated response carry the cursor exactly
   * as the backend emitted it — `?page=2` under PageNumberPagination,
   * whatever scheme a future paginator chooses. Re-deriving the cursor
   * into a specific param (an offset parser against a page-numbered API,
   * say) silently re-fetches page 1 forever, so the query travels
   * verbatim.
   */
  listByLink: (projectId: string, rawQuery: string) =>
    request<PaginatedResponse<SimulationListItem>>(
      `/projects/${projectId}/simulations/${rawQuery ? `?${rawQuery}` : ''}`
    ),

  get: (projectId: string, id: string) =>
    request<Simulation>(`/projects/${projectId}/simulations/${id}/`),

  create: (projectId: string, data: CreateSimulationInput) =>
    request<Simulation>(`/projects/${projectId}/simulations/`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  delete: (projectId: string, id: string) =>
    request<void>(`/projects/${projectId}/simulations/${id}/`, {
      method: 'DELETE',
    }),

  deleteAll: (projectId: string) =>
    request<{ deleted: number; message: string }>(
      `/projects/${projectId}/simulations/delete-all/`,
      { method: 'DELETE' }
    ),

  cancel: (projectId: string, id: string) =>
    request<{ status: string; simulation_id: string }>(
      `/projects/${projectId}/simulations/${id}/cancel/`,
      { method: 'POST' }
    ),

  /**
   * Generate a 2D projection of the agglomerate.
   * Returns image blob (PNG or SVG).
   */
  getProjection: async (
    projectId: string,
    simId: string,
    params: {
      azimuth?: number
      elevation?: number
      format?: 'png' | 'svg'
    } = {}
  ): Promise<Blob> => {
    const res = await authFetch(
      `${API_BASE}/projects/${projectId}/simulations/${simId}/projection/`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          azimuth: params.azimuth ?? 0,
          elevation: params.elevation ?? 0,
          format: params.format ?? 'png',
        }),
      }
    )
    if (!res.ok) {
      throw new ApiError('Failed to generate projection', res.status)
    }
    return res.blob()
  },

  /**
   * Generate batch 2D projections as a ZIP file.
   */
  getProjectionBatch: async (
    projectId: string,
    simId: string,
    params: {
      azimuth_start?: number
      azimuth_end?: number
      azimuth_step?: number
      elevation_start?: number
      elevation_end?: number
      elevation_step?: number
      format?: 'png' | 'svg'
    } = {}
  ): Promise<Blob> => {
    const res = await authFetch(
      `${API_BASE}/projects/${projectId}/simulations/${simId}/projection/batch/`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          azimuth_start: params.azimuth_start ?? 0,
          azimuth_end: params.azimuth_end ?? 150,
          azimuth_step: params.azimuth_step ?? 30,
          elevation_start: params.elevation_start ?? 0,
          elevation_end: params.elevation_end ?? 90,
          elevation_step: params.elevation_step ?? 30,
          format: params.format ?? 'png',
        }),
      }
    )
    if (!res.ok) {
      const contentType = res.headers.get('Content-Type') || ''
      if (contentType.includes('application/json')) {
        const error = await res.json().catch(() => ({}))
        throw new ApiError(
          error.message || error.detail || 'Failed to generate projections',
          res.status,
          error.details
        )
      }

      const text = await res.text().catch(() => '')
      throw new ApiError(text || 'Failed to generate projections', res.status)
    }
    return res.blob()
  },

  /**
   * Export projections using the new mode-based endpoint (grid | fibonacci |
   * legacy). Hits the same URL as `getProjectionBatch` but with a ``mode``
   * field that the backend dispatches on.
   *
   * Sync path (N ≤ 200): backend responds ``200`` + ``application/zip``;
   * resolve with the Blob directly.
   *
   * Async path (N > 200): backend responds ``202`` + JSON ``{job_id}``;
   * poll ``/projections-status/{job_id}/`` every second until the job is
   * ``done`` (then fetch the download URL) or ``failed`` (then reject).
   *
   * ``onProgress`` is invoked on every poll tick while the job is still
   * running so the UI can drive a progress bar. It is never called on the
   * sync path.
   */
  exportProjections: async (
    projectId: string,
    simId: string,
    payload: ExportProjectionsPayload,
    options?: ExportProjectionsOptions
  ): Promise<Blob> => {
    const res = await authFetch(
      `${API_BASE}/projects/${projectId}/simulations/${simId}/projection/batch/`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }
    )

    // Sync path — backend already rendered the ZIP.
    if (res.status === 200) {
      return res.blob()
    }

    // Async path — poll the status endpoint until the Celery job settles.
    if (res.status === 202) {
      const data = (await res.json().catch(() => ({}))) as {
        job_id?: string
      }
      if (!data.job_id) {
        throw new ApiError(
          'Async projection job accepted but no job_id returned',
          502
        )
      }
      return pollProjectionsUntilDone(
        data.job_id,
        options?.onProgress,
        options?.pollIntervalMs,
        options?.maxWaitMs
      )
    }

    // Any other status is an error — surface the JSON detail/message if
    // present, otherwise fall back to the raw text.
    const contentType = res.headers.get('Content-Type') || ''
    if (contentType.includes('application/json')) {
      const error = await res.json().catch(() => ({}))
      throw new ApiError(
        error.message || error.detail || 'Failed to export projections',
        res.status,
        error.details
      )
    }
    const text = await res.text().catch(() => '')
    throw new ApiError(text || 'Failed to export projections', res.status)
  },

  /**
   * Fetch geometry data as binary numpy array.
   * Returns coordinates and radii parsed from .npy format.
   */
  getGeometry: async (id: string): Promise<GeometryData> => {
    const res = await authFetch(`${API_BASE}/simulations/${id}/geometry/`)
    if (!res.ok) {
      throw new ApiError('Failed to fetch geometry', res.status)
    }
    const buffer = await res.arrayBuffer()
    const bytes = new Uint8Array(buffer)

    // Parse numpy .npy header
    // Magic: \x93NUMPY (6 bytes)
    // Version: 1 byte major, 1 byte minor
    // Header length: 2 bytes (v1) or 4 bytes (v2)
    const major = bytes[6]
    let headerLen: number
    let dataOffset: number

    if (major === 1) {
      // Version 1.0: 2-byte header length (little endian)
      headerLen = bytes[8] | (bytes[9] << 8)
      dataOffset = 10 + headerLen
    } else {
      // Version 2.0+: 4-byte header length (little endian)
      headerLen = bytes[8] | (bytes[9] << 8) | (bytes[10] << 16) | (bytes[11] << 24)
      dataOffset = 12 + headerLen
    }

    // Extract the float64 data after the header
    const dataBuffer = buffer.slice(dataOffset)
    const data = new Float64Array(dataBuffer)

    // The data is stored as (N, 4) array: x, y, z, radius
    const numParticles = data.length / 4
    const coordinates: number[][] = []
    const radii: number[] = []

    for (let i = 0; i < numParticles; i++) {
      const offset = i * 4
      coordinates.push([data[offset], data[offset + 1], data[offset + 2]])
      radii.push(data[offset + 3])
    }

    return { coordinates, radii }
  },

  /**
   * Export agglomerate data as CSV.
   * Returns CSV file with properties and per-particle data.
   */
  exportCsv: async (projectId: string, simId: string): Promise<Blob> => {
    const res = await authFetch(
      `${API_BASE}/projects/${projectId}/simulations/${simId}/export/`
    )
    if (!res.ok) {
      throw new ApiError('Failed to export CSV', res.status)
    }
    return res.blob()
  },

  /**
   * Get particle neighbor/adjacency graph.
   * Returns nodes (particles) and edges (connections between touching particles).
   */
  getNeighborGraph: (projectId: string, simId: string) =>
    request<NeighborGraphData>(
      `/projects/${projectId}/simulations/${simId}/neighbor-graph/`
    ),

  /**
   * #486: PH₀ + Ahlfors over the stored geometry, on demand.
   *
   * Synchronous by measurement: Phase 0 timed both at ≤0.01 s on this
   * project's sizes, so there is no job to poll.
   */
  getFractalEstimators: (
    projectId: string,
    simId: string,
    parameters?: Partial<FractalEstimatorParameters>
  ) =>
    request<FractalEstimatorsResult>(
      `/projects/${projectId}/simulations/${simId}/fractal-estimators/`,
      { method: 'POST', body: JSON.stringify(parameters ?? {}) }
    ),

  /**
   * Run 3D box-counting fractal analysis on the agglomerate.
   * This is an on-demand analysis that may take a few seconds.
   */
  getBoxCounting: (
    projectId: string,
    simId: string,
    params?: { points_per_sphere?: number; precision?: number }
  ) =>
    request<BoxCounting3DResult>(
      `/projects/${projectId}/simulations/${simId}/box-counting/${
        params
          ? `?${new URLSearchParams(
              Object.entries(params).map(([k, v]) => [k, String(v)])
            ).toString()}`
          : ''
      }`
    ),

  /**
   * Calculate optical properties using T-Matrix or DDA method.
   */
  calculateOptical: (
    projectId: string,
    simId: string,
    params: {
      method: 'tmatrix' | 'dda'
      wavelength?: number
      refractive_index_n?: number
      refractive_index_k?: number
      medium_index?: number
      dipoles_per_wavelength?: number
    }
  ) =>
    request<{
      method: string
      wavelength: number
      refractive_index: { n: number; k: number }
      medium_index: number
      c_ext: number
      c_sca: number
      c_abs: number
      q_ext: number
      q_sca: number
      q_abs: number
      asymmetry_g: number
      single_scatter_albedo: number
    }>(`/projects/${projectId}/simulations/${simId}/optical/`, {
      method: 'POST',
      body: JSON.stringify(params),
    }),
}

// Image Analyses API
export const analysesApi = {
  list: (projectId: string) =>
    request<PaginatedResponse<ImageAnalysis>>(
      `/projects/${projectId}/analyses/`
    ),

  get: (projectId: string, id: string) =>
    request<ImageAnalysis>(`/projects/${projectId}/analyses/${id}/`),

  create: (projectId: string, data: {
    image: string  // base64 encoded
    image_content_type: string
    preprocessing_params: Record<string, unknown>
    method: string
    method_params: Record<string, unknown>
  }) =>
    request<ImageAnalysis>(`/projects/${projectId}/analyses/`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  delete: (projectId: string, id: string) =>
    request<void>(`/projects/${projectId}/analyses/${id}/`, {
      method: 'DELETE',
    }),
}

// Comparison Sets API
export const comparisonApi = {
  list: (projectId: string) =>
    request<PaginatedResponse<unknown>>(`/projects/${projectId}/comparisons/`),

  create: (projectId: string, data: {
    name: string
    description?: string
    simulations?: string[]
    analyses?: string[]
  }) =>
    request<unknown>(`/projects/${projectId}/comparisons/`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),
}

// FRAKTAL Analysis API
// -----------------------------------------------------------------------------
// FRAKTAL batch analysis — types + polling helper
// (mirrors the ``simulationsApi.exportProjections`` 200/202 + polling pattern)
// -----------------------------------------------------------------------------

// Quality classification types (fraktal-bisection-ux, P5)
export type AnalysisQuality = 'converged' | 'approximate' | 'excluded' | 'failed'
export type FailureReason = 'no_sign_change' | 'kf_negative' | 'iteration_limit' | null

export type FraktalBatchAlgorithm = 'granulated_2012' | 'voxel_2018'

export interface FraktalBatchRequest {
  file: File
  pixels_per_100nm?: number
  autocalibrate_dpo?: boolean
  dpo_hint?: number
  algorithm?: FraktalBatchAlgorithm
  sim_id?: string
  /** Batch origin: "simulation" (from sim results) or "external" (user upload). */
  origin?: 'simulation' | 'external'
  /** DPO from simulation parameters — required when origin="simulation". */
  sim_dpo_nm?: number
}

export interface FraktalBatchImageResult {
  index: number
  filename: string | null
  azimuth: number | null
  elevation: number | null
  fractal_dimension: number | null
  prefactor: number | null
  r_squared: number | null
  n_particles_counted: number | null
  /** Radius of gyration in nm. Frente 9: surfaced from engine FraktalResult.
   *  Optional for backward compat with legacy server responses. */
  rg_nm?: number | null
  error: string | null
  /** Quality classification (fraktal-bisection-ux P5). Optional for backward compat. */
  quality?: AnalysisQuality
  /** Bisection diagnostic fields (fraktal-bisection-ux P5). Optional for backward compat. */
  bisection_iterations?: number | null
  bisection_residual?: number | null
  failure_reason?: FailureReason
  df_estimate?: number | null
  /** The dpo THIS image actually used (#433/#442). Optional for backward
   *  compat with legacy responses that predate per-image calibration. */
  dpo_used?: number | null
  /** #449: occlusion-corrected particle count (additive; null for
   *  failed/voxel/out-of-domain rows and legacy responses). The raw
   *  visual count n_particles_counted stays unchanged. */
  npo_corrected?: number | null
}

/** Aggregate stats for a single metric across a batch (excludes failed images). */
export interface FraktalMetricStats {
  mean: number | null
  std: number | null
  median: number | null
  min: number | null
  max: number | null
}

export interface FraktalBatchStats {
  n_images: number
  n_successful: number
  // Legacy Df-only block (preserved for backward compat).
  mean_df: number | null
  std_df: number | null
  median_df: number | null
  q1_df: number | null
  q3_df: number | null
  min_df: number | null
  max_df: number | null
  // Frente 9: per-metric stats block (additive). May be missing on
  // responses from servers that haven't been deployed yet.
  df?: FraktalMetricStats
  kf?: FraktalMetricStats
  rg?: FraktalMetricStats
  npo?: FraktalMetricStats
  /** #449: view-mean aggregation over corrected rows (additive; missing
   *  on servers without the #449 correction deployed). */
  npo_corrected?: FraktalMetricStats
  // Quality counters (fraktal-bisection-ux P5). Optional for backward compat.
  n_converged?: number
  n_approximate?: number
  n_excluded?: number
  n_failed?: number
  mean_df_inclusive?: number | null
}

export interface FraktalBatchHistogram {
  bin_edges: number[]
  counts: number[]
  rule_used: 'freedman_diaconis' | 'sturges' | 'sqrt'
}

export interface FraktalBatchComparison {
  sim_id: string | null
  sim_name: string | null
  sim_target_df: number | null
  sim_box_counting_df: number | null
  batch_mean_df: number | null
  batch_std_df: number | null
  sorensen_note: string
}

export interface FraktalStudyComparisonImageDf {
  n: number
  mean: number
  median: number
  min: number
  max: number
  n_converged: number
  n_approximate: number
}

/**
 * Batch-vs-linked-simulation comparison block (R12, change
 * fraktal-batch-extensions). Additive to FraktalBatchResult; null when the
 * batch has no linked sim, the sim row was deleted, the sim metric is
 * missing / carries the 0.0 sentinel, or there are zero contributing image
 * values. `sim_df.value` is the SINGLE source for the Df reference marker
 * (R-DELTA-C2) — no top-level duplicate key exists.
 */
export interface FraktalStudyComparison {
  sim_id: string
  images_with_df: number
  images_without_df: number
  image_df: FraktalStudyComparisonImageDf
  sim_df: { value: number; target_df: number | null }
  mean_delta: number | null
  deltas: number[]
  show_sorensen_note: boolean
}

export interface FraktalBatchCalibration {
  source: 'manual' | 'metadata' | 'autocalibrate'
  pixels_per_100nm: number
  dpo_used: number
  autocalibrate_image: number | null
}

export interface FraktalBatchResult {
  /** Batch ID from DB persistence (added by T3.4 polling shape). */
  batch_id?: string
  images: FraktalBatchImageResult[]
  stats: FraktalBatchStats
  histogram: FraktalBatchHistogram | null
  comparison: FraktalBatchComparison | null
  /** R12 study_comparison block. Optional for backward compat with legacy
   *  server responses that predate fraktal-batch-extensions. */
  study_comparison?: FraktalStudyComparison | null
  calibration: FraktalBatchCalibration
}

export interface FraktalBatchListItem {
  id: string
  status: AnalysisStatus
  created_at: string
  completed_at: string | null
  algorithm: string
  calibration_source: string
  dpo_used: number
  autocalibrate_source: string | null
  n_images: number
  n_successful: number
  mean_df: number | null
  std_df: number | null
  median_df: number | null
  min_df: number | null
  max_df: number | null
  original_zip_filename: string
}

export interface FraktalBatchProgress {
  progress: number // 0..1
  current: number
  total: number
  stage: 'autocalibrate' | 'analyzing' | 'aggregating' | 'reanalyzing'
}

export interface FraktalBatchOptions {
  onProgress?: (progress: FraktalBatchProgress) => void
  /** Poll interval for the async path, in ms. Default: 1000 (1 Hz). */
  pollIntervalMs?: number
  /** Total wait budget before giving up, in ms. Default: 30 * 60 * 1000. */
  maxWaitMs?: number
  /** Project ID for the project-scoped batch endpoint. */
  projectId?: string
}

/** Shape returned by GET /batches/{id}/images/{index}/ (drill-down detail). */
export interface FraktalBatchImageDetail {
  batch_id: string
  index: number
  filename: string
  azimuth: number | null
  elevation: number | null
  fractal_dimension: number | null
  prefactor: number | null
  r_squared: number | null
  n_particles_counted: number | null
  error: string | null
  dpo_used: number
  pixels_per_100nm: number
  autocalibrate_source: string | null
  prev_index: number | null
  next_index: number | null
  sim_target_df: number | null
  sim_box_counting_df: number | null
  sorensen_note: string
  /** Whether a scientific PNG variant exists for this image (P5 backend). */
  has_scientific_png: boolean
  /** Which input variant was actually fed to the analyzer. */
  analysis_input_variant?: 'presentation' | 'scientific'
  /** Batch origin: "simulation" (from sim results) or "external" (user upload). */
  batch_origin?: 'simulation' | 'external'
  /** Quality classification (fraktal-bisection-ux P5). Optional for backward compat. */
  quality?: AnalysisQuality
  /** Bisection diagnostic fields (fraktal-bisection-ux P5). Optional for backward compat. */
  bisection_iterations?: number | null
  bisection_residual?: number | null
  failure_reason?: FailureReason
  df_estimate?: number | null
  /** #449: occlusion-corrected particle count (additive; null for
   *  failed/voxel/out-of-domain rows and legacy responses). */
  npo_corrected?: number | null
}

interface FraktalBatchStatusProcessing {
  status: 'processing'
  progress?: number
  current?: number
  total?: number
  stage?: FraktalBatchProgress['stage']
}

interface FraktalBatchStatusDone {
  status: 'done'
  results_url?: string
}

interface FraktalBatchStatusFailed {
  status: 'failed'
  error?: string
}

type FraktalBatchStatusResponse =
  | FraktalBatchStatusProcessing
  | FraktalBatchStatusDone
  | FraktalBatchStatusFailed

async function pollFraktalBatchUntilDone(
  jobId: string,
  onProgress?: (progress: FraktalBatchProgress) => void,
  pollIntervalMs = 1000,
  maxWaitMs = 30 * 60 * 1000
): Promise<FraktalBatchResult> {
  const startedAt = Date.now()
  const statusUrl = `${API_BASE}/fraktal-status/${jobId}/`
  const resultsUrl = `${API_BASE}/fraktal-status/${jobId}/results/`

  while (Date.now() - startedAt < maxWaitMs) {
    const statusRes = await authFetch(statusUrl)
    if (!statusRes.ok) {
      throw new ApiError(
        `Fraktal batch status check failed (HTTP ${statusRes.status})`,
        statusRes.status
      )
    }

    const body = (await statusRes.json().catch(() => ({}))) as
      | FraktalBatchStatusResponse
      | Record<string, never>

    if (body && 'status' in body && body.status === 'done') {
      const dl = await authFetch(resultsUrl)
      if (!dl.ok) {
        throw new ApiError(
          `Fraktal batch results download failed (HTTP ${dl.status})`,
          dl.status
        )
      }
      return (await dl.json()) as FraktalBatchResult
    }

    if (body && 'status' in body && body.status === 'failed') {
      throw new ApiError(body.error || 'Fraktal batch analysis failed', 500)
    }

    if (
      body &&
      'status' in body &&
      body.status === 'processing' &&
      onProgress
    ) {
      onProgress({
        progress: typeof body.progress === 'number' ? body.progress : 0,
        current: typeof body.current === 'number' ? body.current : 0,
        total: typeof body.total === 'number' ? body.total : 0,
        stage: body.stage ?? 'analyzing',
      })
    }

    await new Promise((resolve) => setTimeout(resolve, pollIntervalMs))
  }

  throw new ApiError(
    'Fraktal batch analysis timed out (> 30 minutes without completion)',
    408
  )
}

export const fraktalApi = {
  /**
   * List all FRAKTAL analyses for a project.
   */
  list: (projectId: string) =>
    request<PaginatedResponse<FraktalAnalysis>>(`/projects/${projectId}/fraktal/`),

  /**
   * List all FRAKTAL batches for a project (paginated, newest first).
   */
  listBatches: (projectId: string) =>
    request<PaginatedResponse<FraktalBatchListItem>>(
      `/projects/${projectId}/fraktal/batches/`
    ),

  /**
   * Get a single FRAKTAL analysis.
   */
  get: (projectId: string, id: string) =>
    request<FraktalAnalysis>(`/projects/${projectId}/fraktal/${id}/`),

  /**
   * Create a new FRAKTAL analysis.
   * Supports both uploaded images and simulation projections.
   */
  create: (projectId: string, data: CreateFraktalInput) =>
    request<FraktalAnalysis>(`/projects/${projectId}/fraktal/`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  /**
   * Delete a FRAKTAL analysis.
   */
  delete: (projectId: string, id: string) =>
    request<void>(`/projects/${projectId}/fraktal/${id}/`, {
      method: 'DELETE',
    }),

  /**
   * Delete all FRAKTAL analyses in a project.
   */
  deleteAll: (projectId: string) =>
    request<{ deleted: number; message: string }>(
      `/projects/${projectId}/fraktal/delete-all/`,
      { method: 'DELETE' }
    ),

  /**
   * Re-run a failed or completed FRAKTAL analysis.
   */
  rerun: (projectId: string, id: string) =>
    request<{ message: string; id: string }>(
      `/projects/${projectId}/fraktal/${id}/rerun/`,
      { method: 'POST' }
    ),

  /**
   * Download the original image (only for uploaded_image source).
   */
  getOriginalImage: async (projectId: string, id: string): Promise<Blob> => {
    const res = await authFetch(
      `${API_BASE}/projects/${projectId}/fraktal/${id}/original_image/`
    )
    if (!res.ok) {
      throw new ApiError('Failed to download original image', res.status)
    }
    return res.blob()
  },

  /**
   * Run FRAKTAL batch analysis on a ZIP of projection images.
   *
   * Sync path (N ≤ 30): backend responds ``200`` with the full result payload
   * inline and this resolves with the parsed ``FraktalBatchResult`` directly.
   *
   * Async path (N > 30): backend responds ``202`` + JSON ``{job_id}``;
   * poll ``/fraktal-status/{job_id}/`` every second until the job is
   * ``done`` (then fetch ``/fraktal-status/{job_id}/results/``) or
   * ``failed`` (then reject).
   *
   * ``onProgress`` is invoked on every poll tick while the job is still
   * running so the UI can drive a progress bar. It is never called on the
   * sync path.
   */
  analyzeBatch: async (
    request: FraktalBatchRequest,
    options?: FraktalBatchOptions
  ): Promise<FraktalBatchResult> => {
    const formData = new FormData()
    formData.append('file', request.file)
    if (request.pixels_per_100nm !== undefined) {
      formData.append('pixels_per_100nm', String(request.pixels_per_100nm))
    }
    if (request.autocalibrate_dpo !== undefined) {
      formData.append('autocalibrate_dpo', String(request.autocalibrate_dpo))
    }
    if (request.dpo_hint !== undefined) {
      formData.append('dpo_hint', String(request.dpo_hint))
    }
    if (request.algorithm) {
      formData.append('algorithm', request.algorithm)
    }
    if (request.sim_id) {
      formData.append('sim_id', request.sim_id)
    }
    if (request.origin) {
      formData.append('origin', request.origin)
    }
    if (request.sim_dpo_nm !== undefined) {
      formData.append('sim_dpo_nm', String(request.sim_dpo_nm))
    }

    const batchUrl = options?.projectId
      ? `${API_BASE}/projects/${options.projectId}/fraktal/analyze-batch/`
      : `${API_BASE}/fraktal/analyze-batch/`

    const res = await authFetch(batchUrl, {
      method: 'POST',
      body: formData,
    })

    // Sync path — backend already produced the full result payload.
    if (res.status === 200) {
      return (await res.json()) as FraktalBatchResult
    }

    // Async path — poll the status endpoint until the Celery job settles.
    if (res.status === 202) {
      const data = (await res.json().catch(() => ({}))) as { job_id?: string }
      if (!data.job_id) {
        throw new ApiError(
          'Async fraktal batch job accepted but no job_id returned',
          502
        )
      }
      return pollFraktalBatchUntilDone(
        data.job_id,
        options?.onProgress,
        options?.pollIntervalMs,
        options?.maxWaitMs
      )
    }

    // Any other status is an error — surface the JSON detail/message if
    // present, otherwise fall back to the raw text.
    const contentType = res.headers.get('Content-Type') || ''
    if (contentType.includes('application/json')) {
      const error = await res.json().catch(() => ({}))
      throw new ApiError(
        error.message || error.detail || 'Batch analysis failed',
        res.status,
        error.details
      )
    }
    const text = await res.text().catch(() => '')
    throw new ApiError(text || 'Batch analysis failed', res.status)
  },

  // ---------------------------------------------------------------------------
  // Drill-down + CSV methods (Phase 5: fraktal-drilldown-and-csv)
  // ---------------------------------------------------------------------------

  /**
   * Get batch detail (images list, stats, histogram, comparison, calibration).
   */
  getBatch: (projectId: string, batchId: string) =>
    request<FraktalBatchResult>(
      `/projects/${projectId}/fraktal/batches/${batchId}/`
    ),

  /**
   * Get a single image from a batch (drill-down detail with prev/next).
   */
  getBatchImage: (projectId: string, batchId: string, index: number) =>
    request<FraktalBatchImageDetail>(
      `/projects/${projectId}/fraktal/batches/${batchId}/images/${index}/`
    ),

  /**
   * Build the URL for the PNG image endpoint (for use in ``<img src>``).
   * Does NOT fetch — returns the URL string so the browser handles caching.
   *
   * NOTE: This endpoint requires JWT auth. Raw ``<img src>`` will NOT send
   * the ``Authorization`` header → use ``fetchBatchImagePng`` instead for
   * authenticated display. Kept for consumers that only need the URL string
   * (e.g. download links that go through an ``<a>`` tag or copy-to-clipboard).
   *
   * @param variant — 'presentation' (default, omitted from URL) or 'scientific'
   *   (appends ``?variant=scientific``). Omitting the param preserves backward
   *   compatibility — existing callers without the arg still get the same URL.
   */
  getBatchImagePngUrl: (
    projectId: string,
    batchId: string,
    index: number,
    variant: 'presentation' | 'scientific' = 'presentation'
  ): string => {
    const base = `${API_BASE}/projects/${projectId}/fraktal/batches/${batchId}/images/${index}/png/`
    return variant === 'scientific' ? `${base}?variant=scientific` : base
  },

  /**
   * Fetch the PNG image with authentication (Bearer token via ``authFetch``).
   *
   * Returns the image as a ``Blob`` on 2xx, throws ``ApiError`` on non-2xx.
   * Use ``URL.createObjectURL(blob)`` on the result to display in ``<img>``.
   *
   * @param variant — 'presentation' (default) or 'scientific'. Delegates URL
   *   construction to ``getBatchImagePngUrl`` to keep the variant query param
   *   logic in one place.
   */
  fetchBatchImagePng: async (
    projectId: string,
    batchId: string,
    index: number,
    variant: 'presentation' | 'scientific' = 'presentation'
  ): Promise<Blob> => {
    const url = fraktalApi.getBatchImagePngUrl(projectId, batchId, index, variant)
    const res = await authFetch(url)
    if (!res.ok) {
      throw new ApiError('Failed to load image', res.status)
    }
    return res.blob()
  },

  /**
   * Re-analyze a batch image: POST creates a new FraktalAnalysis from the
   * cached PNG + inherited dpo. Returns { id, status } per backend contract
   * (frente 6 batch_image_reanalyze_view).
   */
  reanalyzeBatchImage: (
    projectId: string,
    batchId: string,
    index: number
  ) =>
    request<{ id: string; status: string }>(
      `/projects/${projectId}/fraktal/batches/${batchId}/images/${index}/reanalyze/`,
      { method: 'POST' }
    ),

  /**
   * Bulk re-analysis of the batch's failed images (R13, change
   * fraktal-batch-extensions). In place by UPDATE per pk; preserves the PNG
   * bytes (hash-equal — no re-rasterization), analysis_input_variant and
   * orientation. Boundary: <=30 failed -> backend responds 200 with the
   * updated batch summary payload (including study_comparison); >30 -> 202
   * {job_id, status: "queued"} and this method polls
   * /fraktal-status/{job_id}/ (the re-analysis task reports {batch_id}, so
   * the existing results endpoint resolves) until done. Zero failed -> 400
   * {code: "no_failed_images"}; non-shared user -> 403.
   *
   * `onProgress` fires on every poll tick (async path only).
   */
  reanalyzeFailedBatch: async (
    projectId: string,
    batchId: string,
    onProgress?: (progress: FraktalBatchProgress) => void
  ): Promise<FraktalBatchResult> => {
    const res = await authFetch(
      `${API_BASE}/projects/${projectId}/fraktal/batches/${batchId}/reanalyze-failed/`,
      { method: 'POST' }
    )

    // Sync path — backend already produced the updated summary payload.
    if (res.status === 200) {
      return (await res.json()) as FraktalBatchResult
    }

    // Async path — poll until the Celery job settles.
    if (res.status === 202) {
      const data = (await res.json().catch(() => ({}))) as { job_id?: string }
      if (!data.job_id) {
        throw new ApiError(
          'Async re-analysis job accepted but no job_id returned',
          502
        )
      }
      return pollFraktalBatchUntilDone(data.job_id, onProgress)
    }

    const contentType = res.headers.get('Content-Type') || ''
    if (contentType.includes('application/json')) {
      const error = await res.json().catch(() => ({}))
      throw new ApiError(
        error.detail || error.message || 'Bulk re-analysis failed',
        res.status,
        error.details
      )
    }
    const text = await res.text().catch(() => '')
    throw new ApiError(text || 'Bulk re-analysis failed', res.status)
  },

  /**
   * Delete a batch and all its images (cascade).
   */
  deleteBatch: (projectId: string, batchId: string) =>
    request<void>(
      `/projects/${projectId}/fraktal/batches/${batchId}/`,
      { method: 'DELETE' }
    ),

  /**
   * Download batch CSV (blob). Triggers browser download via Blob + anchor.
   */
  downloadBatchCsv: async (
    projectId: string,
    batchId: string
  ): Promise<Blob> => {
    const res = await authFetch(
      `${API_BASE}/projects/${projectId}/fraktal/batches/${batchId}/csv/`
    )
    if (!res.ok) {
      throw new ApiError('Failed to download batch CSV', res.status)
    }
    return res.blob()
  },

  /**
   * Download single-image CSV (blob). Triggers browser download via Blob + anchor.
   */
  downloadSingleCsv: async (
    projectId: string,
    analysisId: string
  ): Promise<Blob> => {
    const res = await authFetch(
      `${API_BASE}/projects/${projectId}/fraktal/${analysisId}/csv/`
    )
    if (!res.ok) {
      throw new ApiError('Failed to download single CSV', res.status)
    }
    return res.blob()
  },
}

// Parametric Studies (Batch Simulations) API
export const studiesApi = {
  /**
   * List all parametric studies for a project.
   */
  list: (projectId: string) =>
    request<PaginatedResponse<ParametricStudy>>(`/projects/${projectId}/studies/`),

  /**
   * Get a single parametric study.
   */
  get: (projectId: string, id: string) =>
    request<ParametricStudy>(`/projects/${projectId}/studies/${id}/`),

  /**
   * Create a new parametric study (batch simulations).
   */
  create: (projectId: string, data: CreateParametricStudyInput) =>
    request<ParametricStudy>(`/projects/${projectId}/studies/`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  /**
   * Delete a parametric study.
   */
  delete: (projectId: string, id: string) =>
    request<void>(`/projects/${projectId}/studies/${id}/`, {
      method: 'DELETE',
    }),

  /**
   * Get results for a parametric study.
   */
  getResults: (projectId: string, id: string) =>
    request<ParametricStudyResults>(`/projects/${projectId}/studies/${id}/results/`),

  /**
   * Export study results as CSV.
   */
  exportCsv: async (projectId: string, id: string): Promise<Blob> => {
    const res = await authFetch(
      `${API_BASE}/projects/${projectId}/studies/${id}/export/`
    )
    if (!res.ok) {
      throw new ApiError('Failed to export CSV', res.status)
    }
    return res.blob()
  },

  /**
   * Run box-counting analysis on all completed simulations in the study.
   *
   * Dual response (R3): with a work set ≤30 the backend responds 200 with the
   * sync summary; with >30 it responds 202 `{task_id, total}` and the job must
   * be polled via `boxCountingJobStatus`. Discriminate with `'task_id' in result`.
   */
  runBoxCounting: (
    projectId: string,
    id: string,
    params?: {
      points_per_sphere?: number
      precision?: number
      windowed?: boolean
      force?: boolean
    }
  ) =>
    request<BatchBoxCountingRunResponse>(
      `/projects/${projectId}/studies/${id}/run-box-counting/`,
      {
        method: 'POST',
        body: JSON.stringify(params || {}),
      },
    ),

  /**
   * Poll the status of an async box-counting run (R3, design D5).
   * Canonical payload: `{status: processing|done|failed, progress, current, total, error?}`.
   */
  boxCountingJobStatus: (projectId: string, id: string, taskId: string) =>
    request<BoxCountingJobStatus>(
      `/projects/${projectId}/studies/${id}/run-box-counting/${taskId}/`,
    ),

  /**
   * Cancel an in-flight async box-counting run for the study (#379).
   *
   * Returns 200 with the retired task id. A 409 (no run in flight) surfaces
   * as an ApiError the caller can show; a 404 is the viewset's usual generic
   * ownership refusal.
   */
  cancelBoxCounting: (projectId: string, id: string) =>
    request<BoxCountingCancelResponse>(
      `/projects/${projectId}/studies/${id}/run-box-counting/cancel/`,
      { method: 'POST' },
    ),

  /**
   * Per-config estimator distributions for the study (R5). Raw value arrays
   * are returned — histogram bucketing happens CLIENT-side (sturgesBuckets).
   */
  fractalAnalysisSummary: (projectId: string, id: string) =>
    request<StudyFractalAnalysisSummary>(
      `/projects/${projectId}/studies/${id}/fractal-analysis/`,
    ),

  /**
   * #511: compute the study's fractal estimators after the fact. ≤ 30
   * simulations answer 200 with the summary; more answer 202 with a task id.
   */
  runFractalEstimators: (
    projectId: string,
    id: string,
    params: { estimators: FractalEstimatorName[]; force?: boolean },
  ) =>
    request<BatchBoxCountingRunResponse>(
      `/projects/${projectId}/studies/${id}/run-fractal-estimators/`,
      { method: 'POST', body: JSON.stringify(params) },
    ),

  /**
   * #511: status of the study's deferred fractal-estimators run. Without a
   * task id it reads whatever run the study names (404 when none).
   */
  fractalEstimatorsJobStatus: (projectId: string, id: string, taskId?: string) =>
    request<FractalEstimatorsJobStatus>(
      `/projects/${projectId}/studies/${id}/run-fractal-estimators/status/` +
        (taskId ? `?task_id=${encodeURIComponent(taskId)}` : ''),
    ),

  /** #511: cancel the study's in-flight fractal-estimators run (409 when none). */
  cancelFractalEstimators: (projectId: string, id: string) =>
    request<BoxCountingCancelResponse>(
      `/projects/${projectId}/studies/${id}/run-fractal-estimators/cancel/`,
      { method: 'POST' },
    ),
}

/**
 * #511: poll a deferred fractal-estimators run until it ends. A 404 means the
 * study no longer names this run (cancelled or superseded) and ends as
 * `cancelled`, as the box-counting poller does on request.
 */
export async function pollFractalEstimatorsJobStatus(
  projectId: string,
  studyId: string,
  taskId: string,
  options: {
    intervalMs?: number
    timeoutMs?: number
    onProgress?: (status: FractalEstimatorsJobStatus) => void
    /** Stops the polling (e.g. on unmount); the promise then rejects. */
    signal?: AbortSignal
  } = {},
): Promise<FractalEstimatorsJobStatus> {
  const intervalMs = options.intervalMs ?? 2000
  const deadline = Date.now() + (options.timeoutMs ?? 125 * 60 * 1000)

  const aborted = () => new ApiError('Fractal-estimators job polling stopped', 499)

  for (;;) {
    if (options.signal?.aborted) throw aborted()
    let status: FractalEstimatorsJobStatus
    try {
      status = await studiesApi.fractalEstimatorsJobStatus(projectId, studyId, taskId)
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        return { status: 'cancelled', progress: 0, current: 0, total: 0 }
      }
      throw err
    }
    options.onProgress?.(status)
    if (status.status !== 'processing') {
      return status
    }
    if (Date.now() + intervalMs > deadline) {
      throw new ApiError('Fractal-estimators job polling timed out', 408)
    }
    await new Promise((resolve) => setTimeout(resolve, intervalMs))
    if (options.signal?.aborted) throw aborted()
  }
}

// --- Box-counting async job polling (R3, design D5) ---

export interface PollBoxCountingJobOptions {
  /** Delay between polls in ms (default 2000). */
  intervalMs?: number
  /** Overall deadline in ms (default 125 min: queue + runtime + grace). */
  timeoutMs?: number
  /** Called with every observed status payload, including the final one. */
  onProgress?: (status: BoxCountingJobStatus) => void
  /**
   * Map a 404 from the polled id to the client-side `cancelled` terminal
   * state (#379, JD-A-003/JD-B-002 of ledger dc421b69). OPT-IN: only the
   * call sites that wire a cancel may set it — for every other consumer a
   * 404 is a transport error like before (study deleted, session lost,
   * backend read failure), and silently resolving it as `cancelled`
   * would report failed runs as successful.
   */
  mapNotFoundToCancelled?: boolean
}

/**
 * Poll a box-counting job until it reaches a terminal state (R3.2, #379).
 *
 * Resolves with the FINAL status payload (`failed` resolves — expected
 * terminal; `cancelled` is synthesized from a 404 ONLY when the caller
 * opted in via `mapNotFoundToCancelled` — the cancel cleanup clears the
 * ownership records, so the status route's ownership gate fails closed,
 * and for THAT call site the 404 is the cancellation confirmation). Throws
 * ApiError on other HTTP failures, on any 404 when the option is unset, and
 * when the deadline passes.
 */
export async function pollBoxCountingJobStatus(
  projectId: string,
  studyId: string,
  taskId: string,
  options: PollBoxCountingJobOptions = {},
): Promise<BoxCountingJobStatus> {
  const intervalMs = options.intervalMs ?? 2000
  const deadline = Date.now() + (options.timeoutMs ?? 125 * 60 * 1000)

  for (;;) {
    let status: BoxCountingJobStatus
    try {
      status = await studiesApi.boxCountingJobStatus(projectId, studyId, taskId)
    } catch (err) {
      // A 404 is the cancel's footprint ONLY for callers that wired a
      // cancel (#379): for everyone else it is a transport error and must
      // keep throwing — resolving it would present failed runs as success
      // (JD-A-003/JD-B-002 of ledger dc421b69).
      if (
        options.mapNotFoundToCancelled &&
        err instanceof ApiError &&
        err.status === 404
      ) {
        return { status: 'cancelled', progress: 0, current: 0, total: 0 }
      }
      throw err
    }
    options.onProgress?.(status)
    if (
      status.status === 'done' ||
      status.status === 'failed' ||
      status.status === 'cancelled'
    ) {
      return status
    }
    if (Date.now() + intervalMs > deadline) {
      throw new ApiError('Box-counting job polling timed out', 408)
    }
    await new Promise((resolve) => setTimeout(resolve, intervalMs))
  }
}

// Project Sharing API
import type {
  ProjectSharingData,
  ProjectShare,
  ShareInvitation,
  SharePermission,
} from './types'

export const sharingApi = {
  /**
   * Get collaborators and pending invitations for a project.
   */
  get: (projectId: string) =>
    request<ProjectSharingData>(`/projects/${projectId}/sharing/`),

  /**
   * Invite a user to collaborate on a project.
   */
  invite: (projectId: string, email: string, permission: SharePermission) =>
    request<ProjectShare | ShareInvitation>(`/projects/${projectId}/sharing/invite/`, {
      method: 'POST',
      body: JSON.stringify({ email, permission }),
    }),

  /**
   * Update a collaborator's permission level.
   */
  updatePermission: (projectId: string, shareId: string, permission: SharePermission) =>
    request<ProjectShare>(`/projects/${projectId}/sharing/update/${shareId}/`, {
      method: 'PATCH',
      body: JSON.stringify({ permission }),
    }),

  /**
   * Remove a collaborator or cancel a pending invitation.
   */
  remove: (projectId: string, shareId: string) =>
    request<void>(`/projects/${projectId}/sharing/remove/${shareId}/`, {
      method: 'DELETE',
    }),

  /**
   * Accept a share invitation via token.
   */
  acceptInvitation: (token: string) =>
    request<{ message: string; project_id: string; project_name: string }>(
      `/projects/invitations/${token}/accept/`,
      { method: 'POST' }
    ),
}

// Admin API
export interface AdminUser {
  id: string
  email: string
  first_name: string
  last_name: string
  full_name: string
  email_verified: boolean
  is_staff: boolean
  is_active: boolean
  has_ai_access: boolean
  oauth_provider: string | null
  created_at: string
  last_login: string | null
  project_count: number
  simulation_count: number
  projects: Array<{
    id: string
    name: string
    description: string
    simulation_count: number
    study_count: number
    created_at: string
  }>
}

export interface AdminDashboardData {
  summary: {
    total_users: number
    total_projects: number
    total_simulations: number
  }
  users: AdminUser[]
}

export const adminApi = {
  /**
   * Get admin dashboard data (all users with their projects).
   * Requires staff/superuser permission.
   */
  getDashboard: () => request<AdminDashboardData>('/auth/admin/dashboard/'),

  /**
   * Update a user's details.
   * Requires staff/superuser permission.
   */
  updateUser: (userId: string, data: {
    first_name?: string
    last_name?: string
    is_staff?: boolean
    is_active?: boolean
    email_verified?: boolean
    has_ai_access?: boolean
  }) => request<AdminUser>(`/auth/admin/users/${userId}/`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  }),

  /**
   * Delete a user and all their data.
   * Requires staff/superuser permission.
   */
   deleteUser: (userId: string) =>
    request<{ message: string }>(`/auth/admin/users/${userId}/`, {
      method: 'DELETE',
    }),
}

// ---------------------------------------------------------------------------
// Batch Projection Export — multi-sim study export (batch-projection-export)
// ---------------------------------------------------------------------------

export interface BatchProjectionExportRequest {
  simulation_ids: string[]
  mode: 'grid' | 'fibonacci' | 'legacy'
  config: Record<string, number>
}

export interface BatchProjectionExportResponse {
  job_id: string
  status: string
  total_sims: number
}

/**
 * Trigger a batch projection export across multiple simulations in a study.
 * Returns 202 with job_id for polling.
 */
export async function triggerBatchProjectionExport(
  projectId: string,
  studyId: string,
  body: BatchProjectionExportRequest
): Promise<BatchProjectionExportResponse> {
  const res = await authFetch(
    `${API_BASE}/projects/${projectId}/studies/${studyId}/export-projections/`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }
  )

  if (!res.ok) {
    const error = await res.json().catch(() => ({}))
    throw new ApiError(
      error.detail || error.message || 'Batch projection export failed',
      res.status,
      error.details
    )
  }

  return res.json()
}

export interface BatchProjectionsResult {
  status: string
  download_url?: string
  download_filename?: string
  successful_sims?: number
  failed_sims?: Array<{ sim_id: string; error: string }>
}

/**
 * Poll projections-status/{job_id}/ until done or failed.
 * Calls onProgress on each tick.
 */
export async function pollProjectionsStatus(
  jobId: string,
  onProgress?: (progress: number, current: number, total: number) => void,
  pollIntervalMs = 2000,
  maxWaitMs = 30 * 60 * 1000
): Promise<BatchProjectionsResult> {
  const startedAt = Date.now()
  const statusUrl = `${API_BASE}/projections-status/${jobId}/`

  while (Date.now() - startedAt < maxWaitMs) {
    const statusRes = await authFetch(statusUrl)
    if (!statusRes.ok) {
      throw new ApiError(
        `Projection status check failed (HTTP ${statusRes.status})`,
        statusRes.status
      )
    }

    const body = await statusRes.json().catch(() => ({}))

    if (body.status === 'done') {
      return body as BatchProjectionsResult
    }

    if (body.status === 'failed') {
      throw new ApiError(
        body.error || 'Projection generation failed',
        500
      )
    }

    if (body.status === 'processing' && onProgress) {
      onProgress(
        typeof body.progress === 'number' ? body.progress : 0,
        typeof body.current === 'number' ? body.current : 0,
        typeof body.total === 'number' ? body.total : 0
      )
    }

    await new Promise((resolve) => setTimeout(resolve, pollIntervalMs))
  }

  throw new ApiError(
    'Batch projection export timed out (> 30 minutes)',
    408
  )
}


// ---------------------------------------------------------------------------
// #456 — direct simulation FRAKTAL analysis (server-side projections)
// ---------------------------------------------------------------------------

export type AnalyzeSimulationsMode = 'grid' | 'fibonacci'

export interface AnalyzeSimulationsConfig {
  img_size?: number
  az_step?: number
  el_step?: number
  n_az?: number
  n_el?: number
  n?: number
}

export interface AnalyzeSimulationsRequest {
  /** #512: `'all'` = every completed simulation of the study. */
  simulation_ids: string[] | 'all'
  /** #512: false skips simulations already analyzed with this configuration. */
  force?: boolean
  mode: AnalyzeSimulationsMode
  config?: AnalyzeSimulationsConfig
  algorithm?: FraktalBatchAlgorithm
}

export interface AnalyzeSimulationsBatchRef {
  sim_id: string
  batch_id: string | null
  n_images: number
}

/** 202 queued response, or the 200 synchronous fallback outcome (broker down). */
export interface AnalyzeSimulationsJobResponse {
  job_id?: string
  status: string
  total_sims?: number
  total_images?: number
  batches?: AnalyzeSimulationsBatchRef[]
  failed_sims?: Array<{ sim_id: string; error: string }>
  successful_sims?: number
  /** #512: simulations skipped as already analyzed ("all" or `force` sent). */
  skipped?: number
}

export interface AnalyzeSimulationsOutcome {
  status: 'done'
  batches?: AnalyzeSimulationsBatchRef[]
  failed_sims?: Array<{ sim_id: string; error: string }>
  total_sims?: number
  successful_sims?: number
  skipped?: number
}

export async function triggerAnalyzeSimulations(
  projectId: string,
  studyId: string,
  body: AnalyzeSimulationsRequest
): Promise<AnalyzeSimulationsJobResponse> {
  const res = await authFetch(
    `${API_BASE}/projects/${projectId}/studies/${studyId}/fraktal/analyze-simulations/`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }
  )

  if (!res.ok) {
    const error = await res.json().catch(() => ({}))
    throw new ApiError(
      error.detail || error.message || 'Analyze simulations failed',
      res.status,
      error.details
    )
  }

  return res.json()
}

export async function pollAnalyzeSimulationsStatus(
  jobId: string,
  onProgress?: (
    progress: number,
    current: number,
    total: number,
    stage?: string
  ) => void,
  pollIntervalMs = 2000,
  maxWaitMs = 60 * 60 * 1000,
  signal?: AbortSignal
): Promise<AnalyzeSimulationsOutcome> {
  const startedAt = Date.now()
  const statusUrl = `${API_BASE}/fraktal-status/${jobId}/`

  while (Date.now() - startedAt < maxWaitMs) {
    if (signal?.aborted) {
      throw new ApiError('Analyze simulations cancelled', 499)
    }
    const statusRes = await authFetch(statusUrl)
    if (!statusRes.ok) {
      throw new ApiError(
        `Analysis status check failed (HTTP ${statusRes.status})`,
        statusRes.status
      )
    }

    const body = await statusRes.json().catch(() => ({}))

    if (body.status === 'done') {
      return body as AnalyzeSimulationsOutcome
    }

    if (body.status === 'failed') {
      throw new ApiError(body.error || 'Analyze simulations failed', 500)
    }

    if (body.status === 'processing' && onProgress) {
      onProgress(
        typeof body.progress === 'number' ? body.progress : 0,
        typeof body.current === 'number' ? body.current : 0,
        typeof body.total === 'number' ? body.total : 0,
        typeof body.stage === 'string' ? body.stage : undefined
      )
    }

    await new Promise((resolve) => setTimeout(resolve, pollIntervalMs))
  }

  if (signal?.aborted) {
    throw new ApiError('Analyze simulations cancelled', 499)
  }
  throw new ApiError('Analyze simulations timed out (> 60 minutes)', 408)
}

// ---------------------------------------------------------------------------
// #472 — direct FRAKTAL analysis from a single simulation page
// ---------------------------------------------------------------------------

export interface AnalyzeSimulationProjectionsRequest {
  mode: AnalyzeSimulationsMode
  config?: AnalyzeSimulationsConfig
  algorithm?: FraktalBatchAlgorithm
}

export interface AnalyzeSimulationProjectionsJob {
  job_id?: string
  status: string
  total_views?: number
  // 200 synchronous fallback fields (same shape as the polled outcome)
  batches?: AnalyzeSimulationsBatchRef[]
  failed_sims?: Array<{ sim_id: string; error: string }>
  total_sims?: number
  successful_sims?: number
}

export async function triggerAnalyzeSimulationProjections(
  projectId: string,
  simulationId: string,
  body: AnalyzeSimulationProjectionsRequest
): Promise<AnalyzeSimulationProjectionsJob> {
  const res = await authFetch(
    `${API_BASE}/projects/${projectId}/simulations/${simulationId}/fraktal/analyze-projections/`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }
  )
  if (!res.ok) {
    const error = await res.json().catch(() => ({}))
    throw new ApiError(
      error.detail || error.message || 'Analyze projections failed',
      res.status,
      error.details
    )
  }
  return res.json()
}

// ---------------------------------------------------------------------------
// #333 — known-Df figures: progressive-by-layers box counting
// ---------------------------------------------------------------------------

export interface KnownFigureProgressivePoint {
  level: number
  measured_df: number
  theoretical_df: number
  error: number
  r_squared: number
}

export interface KnownFigureProgressive {
  figure: string
  theoretical_df: number
  points: KnownFigureProgressivePoint[]
}

export async function getKnownFiguresProgressive(
  projectId: string,
  maxLevel: number,
  figure: string = 'sierpinski_carpet'
): Promise<KnownFigureProgressive> {
  const q = `figure=${encodeURIComponent(figure)}&max_level=${maxLevel}`
  return request<KnownFigureProgressive>(
    `/projects/${projectId}/fraktal/known-figures/progressive/?${q}`
  )
}
