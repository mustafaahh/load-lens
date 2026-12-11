export type AlgorithmId =
  | 'round_robin'
  | 'weighted_round_robin'
  | 'least_connections'
  | 'random'

export type TrafficPattern = 'constant' | 'ramp' | 'spike' | 'wave'

export type FailureKind = 'down' | 'restore' | 'slow'

export type RunStatus = 'created' | 'running' | 'paused' | 'finished'

export const ALGORITHM_OPTIONS: ReadonlyArray<{
  value: AlgorithmId
  label: string
}> = [
  { value: 'round_robin', label: 'Round Robin' },
  { value: 'weighted_round_robin', label: 'Weighted Round Robin' },
  { value: 'least_connections', label: 'Least Connections' },
  { value: 'random', label: 'Random' },
]

export interface HealthResponse {
  status: string
}

export interface ServerConfig {
  id: string
  name: string
  capacity_rps: number
  weight: number
  base_latency_ms: number
  max_queue_seconds: number
}

export interface AutoscalePolicy {
  enabled: boolean
  scale_up_util: number
  scale_down_util: number
  cooldown_s: number
  min_servers: number
  max_servers: number
  template: ServerConfig
}

export interface FailureEvent {
  at_s: number
  server_id: string
  kind: FailureKind
  factor: number
}

export interface ScenarioConfig {
  name: string
  servers: ServerConfig[]
  pattern: TrafficPattern
  pattern_params: Record<string, unknown>
  algorithm: AlgorithmId
  duration_s: number
  seed: number
  health_interval_s: number
  health_threshold: number
  sticky_sessions: boolean
  autoscale: AutoscalePolicy
  failures: FailureEvent[]
}

export interface ScenarioResponse {
  id: number
  name: string
  config: ScenarioConfig
  created_at: string
}

export interface DeleteResponse {
  status: string
  id: number
}

export interface RunCreateRequest {
  scenario_id?: number
  scenario?: ScenarioConfig
  config?: ScenarioConfig
  algorithm?: AlgorithmId
}

export interface ServerSummary {
  id: string
  traffic_share: number
  avg_utilization: number
  requests_handled: number
}

export interface RunSummary {
  total_requests: number
  total_errors: number
  error_rate: number
  avg_served_rps: number
  p50_ms: number
  p95_ms: number
  p99_ms: number
  peak_p95_ms: number
  avg_fairness: number
  per_server: ServerSummary[]
  failure_detection_seconds: number[]
  sla_violation_seconds: number
}

export interface RunResponse {
  id: number
  scenario_id: number | null
  algorithm: AlgorithmId
  status: RunStatus
  config: ScenarioConfig
  started_at: string | null
  ended_at: string | null
  summary: RunSummary | null
}

export interface MetricPoint {
  id: number
  run_id: number
  t: number
  offered_rps: number
  served_rps: number
  error_rate: number
  p50_ms: number
  p95_ms: number
  p99_ms: number
}

export interface EventItem {
  id: number
  run_id: number
  t: number
  message: string
}

export interface ServerLiveStat {
  server_id: string
  name: string
  healthy: boolean
  actually_up: boolean
  utilization: number
  traffic_share: number
  active_connections: number
  queue_length: number
  requests_handled: number
}

export interface SampleRequestItem {
  request_id: string
  client_ip: string
  server_id: string
  latency_ms: number
}

export interface LiveTick {
  type: 'tick'
  t: number
  offered_rps: number
  served_rps: number
  error_rate: number
  p50_ms: number
  p95_ms: number
  p99_ms: number
  algorithm: AlgorithmId
  servers: ServerLiveStat[]
  events: string[]
  sample_requests: SampleRequestItem[]
  state: 'running' | 'paused' | 'finished'
}

export interface WsErrorMessage {
  type: 'error'
  message: string
}

export type WsMessage = LiveTick | WsErrorMessage

export interface CompareRequest {
  scenario: ScenarioConfig
  sla_p95_ms?: number
}

export interface CompareAlgorithmResult {
  summary: RunSummary
  sla_passed: boolean
}

export interface CompareResponse {
  sla_p95_ms: number
  results: Record<AlgorithmId, CompareAlgorithmResult>
}

export interface SweepRequest {
  scenario: ScenarioConfig
  min_load: number
  max_load: number
  step: number
  seconds_per_level?: number
  p95_limit_ms?: number
  error_limit?: number
}

export interface SweepPoint {
  load_rps: number
  p95_ms: number
  true_p95_ms: number
  error_rate: number
}

export interface SweepAlgorithmResult {
  points: SweepPoint[]
  breaking_point_rps: number | null
}

export interface SweepResponse {
  load_levels: number[]
  results: Record<AlgorithmId, SweepAlgorithmResult>
}

export interface RecommendRequest {
  scenario: ScenarioConfig
  goal: string
}

export interface RankedAlgorithm {
  algorithm: AlgorithmId
  rank: number
  p95_ms: number
  error_rate: number
  avg_fairness: number
  summary: RunSummary
}

export interface RecommendResponse {
  goal: string
  best_algorithm: AlgorithmId
  ranking: RankedAlgorithm[]
  reason: string
}

export interface CapacityRequest {
  target_rps: number
  template?: ServerConfig
  target_utilization?: number
}

export interface CapacityResponse {
  servers_needed: number
  target_rps: number
  server_capacity_rps: number
  target_utilization: number
  total_capacity_rps: number
  explanation: string
}

export interface ReportCreateRequest {
  run_id?: number
  scenario?: ScenarioConfig
  sla_p95_ms?: number
}

export interface ReportCreateResponse {
  report_id: string
  download_url: string
}

const DEFAULT_API_BASE_URL = 'http://localhost:8000'

function resolveBaseUrl(): string {
  const raw =
    import.meta.env.VITE_API_BASE_URL ??
    import.meta.env.VITE_API_URL ??
    DEFAULT_API_BASE_URL
  return String(raw).trim().replace(/\/+$/, '') || DEFAULT_API_BASE_URL
}

export const API_BASE_URL = resolveBaseUrl()

export function getApiUrl(path: string): string {
  const normalized = path.startsWith('/') ? path : `/${path}`
  return `${API_BASE_URL}${normalized}`
}

export function getWsUrl(path: string): string {
  const normalized = path.startsWith('/') ? path : `/${path}`
  const wsBase = API_BASE_URL.replace(/^http:/i, 'ws:').replace(/^https:/i, 'wss:')
  return `${wsBase}${normalized}`
}

export class ApiError extends Error {
  status: number
  detail: unknown

  constructor(message: string, status: number, detail?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

interface ValidationDetailItem {
  loc?: unknown
  msg?: unknown
}

function formatValidationItems(items: ReadonlyArray<unknown>): string | null {
  const formatted: string[] = []
  for (const item of items) {
    if (typeof item === 'string') {
      formatted.push(item)
      continue
    }
    if (item && typeof item === 'object') {
      const record = item as ValidationDetailItem
      const loc = Array.isArray(record.loc)
        ? record.loc.map(String).join('.')
        : ''
      const msg = typeof record.msg === 'string' ? record.msg : ''
      if (loc && msg) {
        formatted.push(`${loc}: ${msg}`)
      } else if (msg) {
        formatted.push(msg)
      }
    }
  }
  return formatted.length > 0 ? formatted.join('; ') : null
}

function extractErrorMessage(
  body: unknown,
  status: number,
  statusText: string,
): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail
    if (typeof detail === 'string' && detail.trim()) {
      return detail
    }
    if (Array.isArray(detail)) {
      const msg = formatValidationItems(detail)
      if (msg) {
        return msg
      }
    }
  }
  if (typeof body === 'string' && body.trim()) {
    return body.trim()
  }
  const fallback = statusText.trim() || 'Request failed'
  return `Request failed (${status} ${fallback})`
}

export async function apiRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const url = getApiUrl(path)
  const headers = new Headers(init.headers)
  if (init.body !== undefined && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  let response: Response
  try {
    response = await fetch(url, { ...init, headers })
  } catch (err) {
    const reason = err instanceof Error ? err.message : 'Network error'
    throw new ApiError(
      `Cannot reach Load Lens API at ${API_BASE_URL} (${reason}).`,
      0,
      err,
    )
  }

  const contentType = response.headers.get('content-type') ?? ''
  let parsedBody: unknown = null
  if (response.status !== 204) {
    if (contentType.includes('application/json')) {
      try {
        parsedBody = await response.json()
      } catch {
        parsedBody = null
      }
    } else {
      try {
        parsedBody = await response.text()
      } catch {
        parsedBody = null
      }
    }
  }

  if (!response.ok) {
    const message = extractErrorMessage(
      parsedBody,
      response.status,
      response.statusText,
    )
    throw new ApiError(message, response.status, parsedBody)
  }

  return parsedBody as T
}

export const api = {
  getHealth: (): Promise<HealthResponse> => apiRequest<HealthResponse>('/health'),

  listScenarios: (): Promise<ScenarioResponse[]> =>
    apiRequest<ScenarioResponse[]>('/scenarios'),

  getScenario: (scenarioId: number): Promise<ScenarioResponse> =>
    apiRequest<ScenarioResponse>(`/scenarios/${scenarioId}`),

  createScenario: (config: ScenarioConfig): Promise<ScenarioResponse> =>
    apiRequest<ScenarioResponse>('/scenarios', {
      method: 'POST',
      body: JSON.stringify(config),
    }),

  updateScenario: (
    scenarioId: number,
    config: ScenarioConfig,
  ): Promise<ScenarioResponse> =>
    apiRequest<ScenarioResponse>(`/scenarios/${scenarioId}`, {
      method: 'PUT',
      body: JSON.stringify(config),
    }),

  deleteScenario: (scenarioId: number): Promise<DeleteResponse> =>
    apiRequest<DeleteResponse>(`/scenarios/${scenarioId}`, {
      method: 'DELETE',
    }),

  listRuns: (): Promise<RunResponse[]> => apiRequest<RunResponse[]>('/runs'),

  createRun: (payload: RunCreateRequest): Promise<RunResponse> =>
    apiRequest<RunResponse>('/runs', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getRun: (runId: number): Promise<RunResponse> =>
    apiRequest<RunResponse>(`/runs/${runId}`),

  getRunMetrics: (runId: number): Promise<MetricPoint[]> =>
    apiRequest<MetricPoint[]>(`/runs/${runId}/metrics`),

  getRunEvents: (runId: number): Promise<EventItem[]> =>
    apiRequest<EventItem[]>(`/runs/${runId}/events`),

  compareAlgorithms: (payload: CompareRequest): Promise<CompareResponse> =>
    apiRequest<CompareResponse>('/analysis/compare', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  sweepLoads: (payload: SweepRequest): Promise<SweepResponse> =>
    apiRequest<SweepResponse>('/analysis/sweep', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  recommendAlgorithm: (payload: RecommendRequest): Promise<RecommendResponse> =>
    apiRequest<RecommendResponse>('/analysis/recommend', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  planCapacity: (payload: CapacityRequest): Promise<CapacityResponse> =>
    apiRequest<CapacityResponse>('/analysis/capacity', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createReport: (payload: ReportCreateRequest): Promise<ReportCreateResponse> =>
    apiRequest<ReportCreateResponse>('/reports', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getReportDownloadUrl: (reportId: string): string =>
    getApiUrl(`/reports/${encodeURIComponent(reportId)}/download`),
}

// ---- Real container test (Docker validation) ----
export interface RealTestStatus {
  running: boolean
  error?: string
  output?: string
}

export interface RealTestRequest {
  scenario: ScenarioConfig
  algorithm: AlgorithmId
}

export interface RealTestPerServer {
  p95_ms: number
  error_rate: number
  per_server: Record<string, number>
}

export interface RealTestResponse {
  simulator: RealTestPerServer
  real: RealTestPerServer
  comparison: {
    traffic_share_diff_pct: number
    p95_rel_diff_pct: number
    error_rate_diff_pct: number
    accuracy_score: number
  }
}

export async function getRealTestStatus(): Promise<RealTestStatus> {
  return apiRequest<RealTestStatus>('/realtest/status')
}

export async function runRealTest(body: RealTestRequest): Promise<RealTestResponse> {
  return apiRequest<RealTestResponse>('/realtest/run', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}
