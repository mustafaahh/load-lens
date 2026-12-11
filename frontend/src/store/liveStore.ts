import { create } from 'zustand'
import { api } from '../api/client'
import type {
  AlgorithmId,
  EventItem,
  LiveTick,
  MetricPoint,
  RunResponse,
  SampleRequestItem,
  ScenarioConfig,
  ServerConfig,
  ServerLiveStat,
  TrafficPattern,
} from '../api/client'

export type RunMode = 'Simulated' | 'Docker'
export type SimulationSpeed = 1 | 2 | 4
export type RunLifecycleState =
  | 'idle'
  | 'created'
  | 'running'
  | 'paused'
  | 'finished'
export type WsConnectionStatus =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'error'
export type EngineHealthStatus = 'checking' | 'ok' | 'offline'

export interface LiveEventItem {
  id: string
  t: number
  message: string
}

export type ControlAction =
  | { action: 'pause' }
  | { action: 'resume' }
  | { action: 'reset' }
  | { action: 'stop' }
  | { action: 'set_speed'; value: SimulationSpeed }
  | { action: 'set_algorithm'; value: AlgorithmId }
  | {
      action: 'inject_failure'
      server_id: string
      kind?: 'down' | 'slow'
      factor?: number
    }
  | { action: 'restore'; server_id: string }
  | {
      action: 'add_server'
      capacity_rps: number
      weight?: number
      id?: string
      name?: string
    }
  | {
      action: 'set_pattern'
      pattern: TrafficPattern
      params?: Record<string, unknown>
    }

export type ControlSender = (
  actionOrPayload: ControlAction | ControlAction['action'],
  params?: Record<string, unknown>,
) => boolean

const MAX_TICKS_HISTORY = 60
const MAX_EVENTS = 30

let eventSeq = 1
let activeBootstrap: Promise<void> | null = null

function initialServerStats(servers: ReadonlyArray<ServerConfig>): ServerLiveStat[] {
  return servers.map((srv) => ({
    server_id: srv.id,
    name: srv.name,
    healthy: true,
    actually_up: true,
    utilization: 0,
    traffic_share: 0,
    active_connections: 0,
    queue_length: 0,
    requests_handled: 0,
  }))
}

function mapMetricToTick(
  metric: MetricPoint,
  algorithm: AlgorithmId,
  state: 'running' | 'paused' | 'finished',
  servers: ServerLiveStat[],
): LiveTick {
  return {
    type: 'tick',
    t: metric.t,
    offered_rps: metric.offered_rps,
    served_rps: metric.served_rps,
    error_rate: metric.error_rate,
    p50_ms: metric.p50_ms,
    p95_ms: metric.p95_ms,
    p99_ms: metric.p99_ms,
    algorithm,
    servers,
    events: [],
    sample_requests: [],
    state,
  }
}

export interface LiveStoreState {
  runId: number | null
  run: RunResponse | null
  scenarioName: string
  algorithm: AlgorithmId
  mode: RunMode
  speed: SimulationSpeed
  slaTargetMs: number
  runState: RunLifecycleState
  wsStatus: WsConnectionStatus
  engineStatus: EngineHealthStatus
  isBootstrapping: boolean
  error: string | null
  latestTick: LiveTick | null
  ticksHistory: LiveTick[]
  servers: ServerLiveStat[]
  events: LiveEventItem[]
  sampleRequests: SampleRequestItem[]
  sendControl: ControlSender | null

  setRun: (run: RunResponse) => void
  hydrateHistory: (
    run: RunResponse,
    metrics: MetricPoint[],
    events: EventItem[],
  ) => void
  pushTick: (tick: LiveTick) => void
  setRunState: (runState: RunLifecycleState) => void
  setAlgorithm: (algorithm: AlgorithmId) => void
  applyScenarioAlgorithm: (algorithm: AlgorithmId) => void
  setSpeed: (speed: SimulationSpeed) => void
  setMode: (mode: RunMode) => void
  setSlaTargetMs: (slaTargetMs: number) => void
  setWsStatus: (wsStatus: WsConnectionStatus) => void
  setEngineStatus: (engineStatus: EngineHealthStatus) => void
  setBootstrapping: (isBootstrapping: boolean) => void
  setError: (error: string | null) => void
  setSendControl: (sender: ControlSender | null) => void
  resetRunData: () => void
}

export const useLiveStore = create<LiveStoreState>((set) => ({
  runId: null,
  run: null,
  scenarioName: '—',
  algorithm: 'least_connections',
  mode: 'Simulated',
  speed: 1,
  slaTargetMs: 300,
  runState: 'idle',
  wsStatus: 'disconnected',
  engineStatus: 'checking',
  isBootstrapping: false,
  error: null,
  latestTick: null,
  ticksHistory: [],
  servers: [],
  events: [],
  sampleRequests: [],
  sendControl: null,

  setRun: (run) =>
    set((state) => {
      const sameRun = state.runId === run.id
      return {
        runId: run.id,
        run,
        scenarioName: run.config.name,
        algorithm: run.algorithm,
        runState: run.status,
        error: null,
        latestTick: sameRun ? state.latestTick : null,
        ticksHistory: sameRun ? state.ticksHistory : [],
        servers: sameRun ? state.servers : initialServerStats(run.config.servers),
        events: sameRun ? state.events : [],
        sampleRequests: sameRun ? state.sampleRequests : [],
      }
    }),

  hydrateHistory: (run, metrics, events) =>
    set((state) => {
      if (state.runId !== run.id) {
        return state
      }
      const tickState: 'running' | 'paused' | 'finished' =
        run.status === 'paused'
          ? 'paused'
          : run.status === 'finished'
            ? 'finished'
            : 'running'
      const initialServers =
        state.servers.length > 0
          ? state.servers
          : initialServerStats(run.config.servers)
      const recentMetrics = metrics.slice(-MAX_TICKS_HISTORY)
      const ticks = recentMetrics.map((m) =>
        mapMetricToTick(m, run.algorithm, tickState, initialServers),
      )
      const hydratedEvents: LiveEventItem[] = events
        .slice(-MAX_EVENTS)
        .reverse()
        .map((ev) => ({
          id: `db-${ev.id}`,
          t: ev.t,
          message: ev.message,
        }))
      return {
        ticksHistory: ticks,
        latestTick: ticks.length > 0 ? ticks[ticks.length - 1] : state.latestTick,
        events: hydratedEvents,
      }
    }),

  pushTick: (tick) =>
    set((state) => {
      const prevLast =
        state.ticksHistory.length > 0
          ? state.ticksHistory[state.ticksHistory.length - 1]
          : null
      const restarted = prevLast !== null && tick.t < prevLast.t

      let nextHistory: LiveTick[]
      if (restarted) {
        nextHistory = [tick]
      } else if (prevLast !== null && tick.t === prevLast.t) {
        nextHistory = [...state.ticksHistory.slice(0, -1), tick].slice(
          -MAX_TICKS_HISTORY,
        )
      } else {
        nextHistory = [...state.ticksHistory, tick].slice(-MAX_TICKS_HISTORY)
      }

      const incomingEvents: LiveEventItem[] = tick.events
        .slice()
        .reverse()
        .map((message) => ({
          id: `ws-${tick.t}-${eventSeq++}`,
          t: tick.t,
          message,
        }))

      const baseEvents = restarted ? [] : state.events
      const nextEvents =
        incomingEvents.length > 0
          ? [...incomingEvents, ...baseEvents].slice(0, MAX_EVENTS)
          : baseEvents

      return {
        latestTick: tick,
        ticksHistory: nextHistory,
        servers: tick.servers,
        events: nextEvents,
        sampleRequests: tick.sample_requests,
        algorithm: tick.algorithm,
        runState: tick.state,
        error: null,
      }
    }),

  setRunState: (runState) => set({ runState }),
  setAlgorithm: (algorithm) => set({ algorithm }),
  applyScenarioAlgorithm: (algorithm) =>
    set((state) => ({
      algorithm,
      run: state.run
        ? {
            ...state.run,
            algorithm,
            config: {
              ...state.run.config,
              algorithm,
            },
          }
        : null,
    })),
  setSpeed: (speed) => set({ speed }),
  setMode: (mode) => set({ mode }),
  setSlaTargetMs: (slaTargetMs) =>
    set({
      slaTargetMs:
        Number.isFinite(slaTargetMs) && slaTargetMs > 0 ? slaTargetMs : 300,
    }),
  setWsStatus: (wsStatus) => set({ wsStatus }),
  setEngineStatus: (engineStatus) => set({ engineStatus }),
  setBootstrapping: (isBootstrapping) => set({ isBootstrapping }),
  setError: (error) => set({ error }),
  setSendControl: (sendControl) => set({ sendControl }),

  resetRunData: () =>
    set((state) => ({
      latestTick: null,
      ticksHistory: [],
      events: [],
      sampleRequests: [],
      algorithm: state.run?.config.algorithm ?? state.algorithm,
      servers: state.run ? initialServerStats(state.run.config.servers) : [],
      error: null,
    })),
}))

export async function bootstrapInitialRun(): Promise<void> {
  if (activeBootstrap) {
    return activeBootstrap
  }
  if (useLiveStore.getState().runId !== null) {
    return
  }

  activeBootstrap = (async () => {
    const store = useLiveStore.getState()
    store.setBootstrapping(true)
    store.setError(null)
    try {
      const runs = await api.listRuns()
      const activeRun = runs.find(
        (r) =>
          r.status === 'running' ||
          r.status === 'paused' ||
          r.status === 'created',
      )

      if (activeRun) {
        useLiveStore.getState().setRun(activeRun)
        if (activeRun.status === 'running' || activeRun.status === 'paused') {
          const [metrics, events] = await Promise.all([
            api.getRunMetrics(activeRun.id),
            api.getRunEvents(activeRun.id),
          ])
          useLiveStore.getState().hydrateHistory(activeRun, metrics, events)
        }
        return
      }

      const scenarios = await api.listScenarios()
      if (scenarios.length === 0) {
        throw new Error('No scenarios are available to start a simulation run.')
      }

      const created = await api.createRun({ scenario_id: scenarios[0].id })
      useLiveStore.getState().setRun(created)
    } catch (err) {
      const message =
        err instanceof Error ? err.message : 'Failed to initialize simulation run.'
      useLiveStore.getState().setError(message)
    } finally {
      useLiveStore.getState().setBootstrapping(false)
      activeBootstrap = null
    }
  })()

  return activeBootstrap
}

export async function createAndConnectRun(options?: {
  scenarioId?: number | null
  config?: ScenarioConfig
  algorithm?: AlgorithmId
}): Promise<RunResponse | null> {
  const store = useLiveStore.getState()
  store.setBootstrapping(true)
  store.setError(null)
  try {
    let created: RunResponse
    if (options?.scenarioId != null) {
      created = await api.createRun({
        scenario_id: options.scenarioId,
        algorithm: options.algorithm,
      })
    } else if (options?.config) {
      created = await api.createRun({
        config: options.config,
        algorithm: options.algorithm,
      })
    } else {
      const scenarios = await api.listScenarios()
      if (scenarios.length === 0) {
        throw new Error('No scenarios are available to start a simulation run.')
      }
      created = await api.createRun({
        scenario_id: scenarios[0].id,
        algorithm: options?.algorithm,
      })
    }
    useLiveStore.getState().setRun(created)
    return created
  } catch (err) {
    const message =
      err instanceof Error ? err.message : 'Failed to create simulation run.'
    useLiveStore.getState().setError(message)
    return null
  } finally {
    useLiveStore.getState().setBootstrapping(false)
  }
}
