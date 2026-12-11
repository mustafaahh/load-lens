import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ALGORITHM_OPTIONS, api } from '../api/client'
import type {
  AlgorithmId,
  FailureEvent,
  FailureKind,
  ScenarioConfig,
  ScenarioResponse,
  ServerConfig,
  TrafficPattern,
} from '../api/client'
import { Button, Panel, Slider } from '../components/ui'
import { createAndConnectRun, useLiveStore } from '../store/liveStore'
import { useToastStore } from '../store/toastStore'
import { getRealTestStatus, runRealTest } from '../api/client'

interface PatternParamMeta {
  key: string
  min: number
  step: number
}

interface PatternDefinition {
  id: TrafficPattern
  label: string
  params: ReadonlyArray<PatternParamMeta>
  defaults: Record<string, number>
}

const PATTERN_DEFS: ReadonlyArray<PatternDefinition> = [
  {
    id: 'constant',
    label: 'Constant',
    params: [{ key: 'rate', min: 0, step: 10 }],
    defaults: { rate: 240 },
  },
  {
    id: 'ramp',
    label: 'Ramp-up',
    params: [
      { key: 'start_rate', min: 0, step: 10 },
      { key: 'end_rate', min: 0, step: 10 },
      { key: 'duration_s', min: 1, step: 5 },
    ],
    defaults: { start_rate: 80, end_rate: 500, duration_s: 120 },
  },
  {
    id: 'spike',
    label: 'Spike',
    params: [
      { key: 'base_rate', min: 0, step: 10 },
      { key: 'peak_rate', min: 0, step: 10 },
      { key: 'spike_at_s', min: 0, step: 1 },
      { key: 'spike_len_s', min: 1, step: 1 },
      { key: 'repeat_every_s', min: 0, step: 1 },
    ],
    defaults: {
      base_rate: 200,
      peak_rate: 540,
      spike_at_s: 20,
      spike_len_s: 8,
      repeat_every_s: 40,
    },
  },
  {
    id: 'wave',
    label: 'Wave',
    params: [
      { key: 'base_rate', min: 0, step: 10 },
      { key: 'amplitude', min: 0, step: 10 },
      { key: 'period_s', min: 1, step: 1 },
    ],
    defaults: { base_rate: 260, amplitude: 150, period_s: 36 },
  },
]

const MAX_SERVERS = 8
const WEIGHT_OPTIONS = [1, 2, 3, 4, 5] as const
const FAILURE_KINDS: ReadonlyArray<FailureKind> = ['down', 'restore', 'slow']

function cloneScenarioConfig(config: ScenarioConfig): ScenarioConfig {
  return JSON.parse(JSON.stringify(config)) as ScenarioConfig
}

function createDefaultDraft(): ScenarioConfig {
  return {
    name: 'Custom scenario',
    servers: [
      { id: 'srv-01', name: 'srv-01', capacity_rps: 120, weight: 3, base_latency_ms: 15, max_queue_seconds: 2 },
      { id: 'srv-02', name: 'srv-02', capacity_rps: 120, weight: 3, base_latency_ms: 15, max_queue_seconds: 2 },
      { id: 'srv-03', name: 'srv-03', capacity_rps: 80, weight: 2, base_latency_ms: 15, max_queue_seconds: 2 },
      { id: 'srv-04', name: 'srv-04', capacity_rps: 80, weight: 2, base_latency_ms: 15, max_queue_seconds: 2 },
      { id: 'srv-05', name: 'srv-05', capacity_rps: 40, weight: 1, base_latency_ms: 15, max_queue_seconds: 2 },
    ],
    pattern: 'wave',
    pattern_params: { base_rate: 260, amplitude: 150, period_s: 36 },
    algorithm: 'least_connections',
    duration_s: 90,
    seed: 42,
    health_interval_s: 2,
    health_threshold: 3,
    sticky_sessions: false,
    autoscale: {
      enabled: false,
      scale_up_util: 0.75,
      scale_down_util: 0.3,
      cooldown_s: 10,
      min_servers: 2,
      max_servers: 8,
      template: {
        id: 'autoscale-template',
        name: 'Autoscale Server',
        capacity_rps: 80,
        weight: 2,
        base_latency_ms: 15,
        max_queue_seconds: 2,
      },
    },
    failures: [],
  }
}

function nextServerId(servers: ReadonlyArray<ServerConfig>): string {
  const existing = new Set(servers.map((s) => s.id))
  for (let i = 1; i <= 99; i += 1) {
    const candidate = `srv-${String(i).padStart(2, '0')}`
    if (!existing.has(candidate)) {
      return candidate
    }
  }
  return `srv-${servers.length + 1}`
}

function normalizePatternParams(
  pattern: TrafficPattern,
  rawParams: Record<string, unknown>,
): Record<string, number> {
  const def = PATTERN_DEFS.find((p) => p.id === pattern) ?? PATTERN_DEFS[3]
  const resolved: Record<string, number> = { ...def.defaults }
  for (const param of def.params) {
    const val = rawParams[param.key]
    if (typeof val === 'number' && Number.isFinite(val)) {
      resolved[param.key] = val
    }
  }
  return resolved
}

function validateDraft(draft: ScenarioConfig): string | null {
  if (!draft.name.trim()) {
    return 'Scenario name is required.'
  }
  if (draft.servers.length === 0) {
    return 'Server pool must contain at least one server.'
  }
  if (draft.servers.length > MAX_SERVERS) {
    return `Server pool supports at most ${MAX_SERVERS} servers.`
  }

  const seenIds = new Set<string>()
  for (const srv of draft.servers) {
    if (!srv.name.trim()) {
      return `Server "${srv.id}" must have a non-empty name.`
    }
    if (seenIds.has(srv.id)) {
      return `Duplicate server id "${srv.id}".`
    }
    seenIds.add(srv.id)
    if (!Number.isFinite(srv.capacity_rps) || srv.capacity_rps < 20 || srv.capacity_rps > 200) {
      return `Server "${srv.name}" capacity must be between 20 and 200 RPS.`
    }
    if (!Number.isInteger(srv.weight) || srv.weight < 1 || srv.weight > 5) {
      return `Server "${srv.name}" weight must be an integer between 1 and 5.`
    }
  }

  const def = PATTERN_DEFS.find((p) => p.id === draft.pattern)
  if (!def) {
    return `Unsupported pattern "${draft.pattern}".`
  }
  for (const param of def.params) {
    const val = Number(draft.pattern_params[param.key])
    if (!Number.isFinite(val)) {
      return `Pattern parameter "${param.key}" must be a valid number.`
    }
    if (val < param.min) {
      return `Pattern parameter "${param.key}" must be at least ${param.min}.`
    }
  }

  if (
    !Number.isInteger(draft.health_interval_s) ||
    draft.health_interval_s < 1 ||
    draft.health_interval_s > 10
  ) {
    return 'Health check interval must be between 1 and 10 seconds.'
  }
  if (
    !Number.isInteger(draft.health_threshold) ||
    draft.health_threshold < 1 ||
    draft.health_threshold > 6
  ) {
    return 'Failure threshold must be between 1 and 6 misses.'
  }

  for (const failure of draft.failures) {
    if (!seenIds.has(failure.server_id)) {
      return `Scheduled failure references unknown server "${failure.server_id}".`
    }
    if (!Number.isInteger(failure.at_s) || failure.at_s < 0) {
      return 'Scheduled failure time must be a non-negative integer.'
    }
    if (failure.kind === 'slow' && (!Number.isFinite(failure.factor) || failure.factor <= 0 || failure.factor > 1)) {
      return 'Slow failure factor must be between 0 and 1.'
    }
  }

  if (!Number.isInteger(draft.duration_s) || draft.duration_s <= 0) {
    return 'Scenario duration_s must be a positive integer.'
  }

  return null
}

function buildSubmitConfig(
  draft: ScenarioConfig,
  stoppedServerIds: Record<string, boolean>,
): ScenarioConfig {
  const cloned = cloneScenarioConfig(draft)
  cloned.name = cloned.name.trim()
  cloned.servers = cloned.servers.map((srv) => ({
    ...srv,
    name: srv.name.trim(),
  }))
  cloned.pattern_params = normalizePatternParams(
    cloned.pattern,
    cloned.pattern_params,
  )

  const extraFailures: FailureEvent[] = []
  for (const srv of cloned.servers) {
    if (stoppedServerIds[srv.id]) {
      const alreadyAtZero = cloned.failures.some(
        (f) => f.server_id === srv.id && f.at_s === 0 && f.kind === 'down',
      )
      if (!alreadyAtZero) {
        extraFailures.push({
          at_s: 0,
          server_id: srv.id,
          kind: 'down',
          factor: 0.5,
        })
      }
    }
  }
  if (extraFailures.length > 0) {
    cloned.failures = [...extraFailures, ...cloned.failures].sort(
      (a, b) => a.at_s - b.at_s,
    )
  }

  return cloned
}

export function SimulationLab() {
  const navigate = useNavigate()
  const pushToast = useToastStore((s) => s.pushToast)
  const activeRun = useLiveStore((s) => s.run)
  const liveServers = useLiveStore((s) => s.servers)
  const wsStatus = useLiveStore((s) => s.wsStatus)
  const runState = useLiveStore((s) => s.runState)
  const sendControl = useLiveStore((s) => s.sendControl)

  const [scenarios, setScenarios] = useState<ScenarioResponse[]>([])
  const [selectedScenarioId, setSelectedScenarioId] = useState<number | null>(null)
  const [draft, setDraft] = useState<ScenarioConfig>(() =>
    activeRun ? cloneScenarioConfig(activeRun.config) : createDefaultDraft(),
  )
  const [stoppedServerIds, setStoppedServerIds] = useState<Record<string, boolean>>({})
  const [connectionDraining, setConnectionDraining] = useState(true)
  const [isLoadingScenarios, setIsLoadingScenarios] = useState(true)
  const [isSaving, setIsSaving] = useState(false)
  const [isDeleting, setIsDeleting] = useState(false)
  const [isStarting, setIsStarting] = useState(false)

  const [newFailureServerId, setNewFailureServerId] = useState<string>(
    () => draft.servers[0]?.id ?? 'srv-01',
  )
  const [newFailureAtS, setNewFailureAtS] = useState<string>('15')
  const [newFailureKind, setNewFailureKind] = useState<FailureKind>('down')
  const [newFailureFactor, setNewFailureFactor] = useState<string>('0.5')

  useEffect(() => {
    let active = true
    const load = async () => {
      try {
        const list = await api.listScenarios()
        if (!active) {
          return
        }
        setScenarios(list)
        if (useLiveStore.getState().run === null && list.length > 0) {
          const initial = cloneScenarioConfig(list[0].config)
          setDraft(initial)
          setNewFailureServerId(initial.servers[0]?.id ?? 'srv-01')
        }
      } catch (err) {
        if (active) {
          const msg = err instanceof Error ? err.message : 'Failed to load scenarios.'
          pushToast('danger', 'Load scenarios failed', msg)
        }
      } finally {
        if (active) {
          setIsLoadingScenarios(false)
        }
      }
    }
    void load()
    return () => {
      active = false
    }
  }, [pushToast])

  const selectedScenario =
    selectedScenarioId !== null
      ? scenarios.find((sc) => sc.id === selectedScenarioId) ?? null
      : null

  const activePatternDef =
    PATTERN_DEFS.find((p) => p.id === draft.pattern) ?? PATTERN_DEFS[3]

  const isLiveTarget =
    wsStatus === 'connected' &&
    runState !== 'finished' &&
    activeRun !== null &&
    activeRun.config.name === draft.name

  const handleLoadScenario = (rawId: string) => {
    if (!rawId) {
      setSelectedScenarioId(null)
      return
    }
    const id = Number(rawId)
    const found = scenarios.find((sc) => sc.id === id)
    if (!found) {
      return
    }
    const cloned = cloneScenarioConfig(found.config)
    setSelectedScenarioId(found.id)
    setDraft(cloned)
    setStoppedServerIds({})
    setNewFailureServerId(cloned.servers[0]?.id ?? 'srv-01')
  }

  const handleServerUpdate = (
    serverId: string,
    patch: Partial<ServerConfig>,
  ) => {
    setDraft((prev) => ({
      ...prev,
      servers: prev.servers.map((srv) =>
        srv.id === serverId ? { ...srv, ...patch } : srv,
      ),
    }))
  }

  const handleAddServer = () => {
    if (draft.servers.length >= MAX_SERVERS) {
      pushToast(
        'warn',
        'Server limit reached',
        `Maximum of ${MAX_SERVERS} servers allowed.`,
      )
      return
    }
    const newId = nextServerId(draft.servers)
    const nextServer: ServerConfig = {
      id: newId,
      name: newId,
      capacity_rps: 80,
      weight: 2,
      base_latency_ms: 15,
      max_queue_seconds: 2,
    }
    setDraft((prev) => ({
      ...prev,
      servers: [...prev.servers, nextServer],
    }))
  }

  const handleRemoveServer = (serverId: string) => {
    if (draft.servers.length <= 1) {
      pushToast('warn', 'Cannot remove server', 'At least one server is required.')
      return
    }
    const remaining = draft.servers.filter((srv) => srv.id !== serverId)
    if (newFailureServerId === serverId) {
      setNewFailureServerId(remaining[0]?.id ?? '')
    }
    setDraft((prev) => ({
      ...prev,
      servers: prev.servers.filter((srv) => srv.id !== serverId),
      failures: prev.failures.filter((f) => f.server_id !== serverId),
    }))
    setStoppedServerIds((prev) => {
      const copy = { ...prev }
      delete copy[serverId]
      return copy
    })
  }

  const handleToggleServerStop = (serverId: string) => {
    const liveMatch = isLiveTarget
      ? liveServers.find((s) => s.server_id === serverId)
      : undefined
    if (liveMatch && sendControl) {
      if (liveMatch.actually_up) {
        sendControl('inject_failure', { server_id: serverId, kind: 'down' })
        pushToast('warn', 'Server stopped', `Sent down signal to ${serverId}.`)
      } else {
        sendControl('restore', { server_id: serverId })
        pushToast('ok', 'Server restored', `Sent restore signal to ${serverId}.`)
      }
      return
    }

    setStoppedServerIds((prev) => ({
      ...prev,
      [serverId]: !prev[serverId],
    }))
  }

  const handleSelectPattern = (patternId: TrafficPattern) => {
    const def = PATTERN_DEFS.find((p) => p.id === patternId)
    if (!def) {
      return
    }
    setDraft((prev) => ({
      ...prev,
      pattern: patternId,
      pattern_params: { ...def.defaults },
    }))
  }

  const handlePatternParamChange = (key: string, rawValue: string) => {
    const num = rawValue === '' ? Number.NaN : Number(rawValue)
    setDraft((prev) => ({
      ...prev,
      pattern_params: {
        ...prev.pattern_params,
        [key]: Number.isFinite(num) ? num : rawValue,
      },
    }))
  }

  const handleAddFailure = () => {
    const atS = Number(newFailureAtS)
    const factor = newFailureKind === 'slow' ? Number(newFailureFactor) : 0.5
    if (!newFailureServerId || !draft.servers.some((s) => s.id === newFailureServerId)) {
      pushToast('danger', 'Invalid failure event', 'Select a valid server.')
      return
    }
    if (!Number.isInteger(atS) || atS < 0) {
      pushToast(
        'danger',
        'Invalid failure time',
        'Time (s) must be a non-negative integer.',
      )
      return
    }
    if (
      newFailureKind === 'slow' &&
      (!Number.isFinite(factor) || factor <= 0 || factor > 1)
    ) {
      pushToast(
        'danger',
        'Invalid slow factor',
        'Slow factor must be between 0 and 1.',
      )
      return
    }
    const nextEvent: FailureEvent = {
      at_s: atS,
      server_id: newFailureServerId,
      kind: newFailureKind,
      factor,
    }
    setDraft((prev) => ({
      ...prev,
      failures: [...prev.failures, nextEvent].sort((a, b) => a.at_s - b.at_s),
    }))
  }

  const handleRemoveFailure = (index: number) => {
    setDraft((prev) => ({
      ...prev,
      failures: prev.failures.filter((_, idx) => idx !== index),
    }))
  }

  const handleSaveScenario = async () => {
    const validationError = validateDraft(draft)
    if (validationError) {
      pushToast('danger', 'Validation error', validationError)
      return
    }

    const payload = buildSubmitConfig(draft, stoppedServerIds)
    setIsSaving(true)
    try {
      if (selectedScenarioId !== null) {
        const updated = await api.updateScenario(selectedScenarioId, payload)
        setScenarios((prev) =>
          prev.map((item) => (item.id === updated.id ? updated : item)),
        )
        setDraft(cloneScenarioConfig(updated.config))
        setStoppedServerIds({})
        pushToast('ok', 'Scenario updated', `Updated "${updated.name}".`)
      } else {
        const created = await api.createScenario(payload)
        setScenarios((prev) => [...prev, created])
        setSelectedScenarioId(created.id)
        setDraft(cloneScenarioConfig(created.config))
        setStoppedServerIds({})
        pushToast('ok', 'Scenario saved', `Saved "${created.name}".`)
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to save scenario.'
      pushToast('danger', 'Save failed', msg)
    } finally {
      setIsSaving(false)
    }
  }

  const handleDeleteScenario = async () => {
    if (selectedScenarioId === null) {
      return
    }
    const deletedId = selectedScenarioId
    const deletedName = selectedScenario?.name ?? draft.name
    setIsDeleting(true)
    try {
      await api.deleteScenario(deletedId)
      setScenarios((prev) => prev.filter((sc) => sc.id !== deletedId))
      setSelectedScenarioId(null)
      pushToast('info', 'Scenario deleted', `Deleted "${deletedName}".`)
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to delete scenario.'
      pushToast('danger', 'Delete failed', msg)
    } finally {
      setIsDeleting(false)
    }
  }

  const handleStartRun = async () => {
    const validationError = validateDraft(draft)
    if (validationError) {
      pushToast('danger', 'Validation error', validationError)
      return
    }

    const payload = buildSubmitConfig(draft, stoppedServerIds)
    const matchesSavedScenario =
      selectedScenario !== null &&
      JSON.stringify(payload) === JSON.stringify(selectedScenario.config)

    setIsStarting(true)
    try {
      if (wsStatus === 'connected' && runState !== 'finished' && sendControl) {
        sendControl('stop')
      }

      const created = matchesSavedScenario
        ? await createAndConnectRun({ scenarioId: selectedScenario.id })
        : await createAndConnectRun({ config: payload })

      if (!created) {
        const storeError =
          useLiveStore.getState().error ?? 'Failed to create simulation run.'
        pushToast('danger', 'Start run failed', storeError)
        return
      }

      pushToast('ok', 'Run started', `Running "${created.config.name}".`)
      navigate('/')
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to start run.'
      pushToast('danger', 'Start run failed', msg)
    } finally {
      setIsStarting(false)
    }
  }

  const busy = isSaving || isDeleting || isStarting

  // ---- Real container test state ----
  const [realStatus, setRealStatus] = useState<{ running: boolean }>({ running: false })
  const [realMode, setRealMode] = useState(false)
  const [realRunning, setRealRunning] = useState(false)
  const [realResult, setRealResult] = useState<null | {
    comparison: { accuracy_score: number; traffic_share_diff_pct: number; p95_rel_diff_pct: number; error_rate_diff_pct: number }
    simulator: { p95_ms: number; error_rate: number; per_server: Record<string, number> }
    real: { p95_ms: number; error_rate: number; per_server: Record<string, number> }
  }>(null)

  useEffect(() => {
    let cancelled = false
    const check = async () => {
      try {
        const s = await getRealTestStatus()
        if (!cancelled) setRealStatus({ running: !!s.running })
      } catch {
        if (!cancelled) setRealStatus({ running: false })
      }
    }
    check()
    const id = setInterval(check, 5000)
    return () => { cancelled = true; clearInterval(id) }
  }, [])

  const handleRunReal = async () => {
    if (!draft) {
      pushToast('danger', 'No scenario', 'No active scenario to test.')
      return
    }
    setRealRunning(true)
    setRealResult(null)
    try {
      const res = await runRealTest({
        scenario: draft,
        algorithm: (useLiveStore.getState().algorithm ?? 'round_robin') as AlgorithmId,
      })
      setRealResult(res)
      pushToast('ok', 'Real test complete', `Accuracy: ${res.comparison.accuracy_score.toFixed(1)}%`)
    } catch (err) {
      pushToast('danger', 'Real test failed', err instanceof Error ? err.message : 'Unknown error')
    } finally {
      setRealRunning(false)
    }
  }
  return (
    <div className="flex flex-col gap-3">
      <Panel bodyClassName="p-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex min-w-[200px] flex-1 items-center gap-2">
            <label
              htmlFor="lab-scenario-name"
              className="whitespace-nowrap text-xs font-medium text-muted"
            >
              Scenario
            </label>
            <input
              id="lab-scenario-name"
              aria-label="Scenario name"
              type="text"
              value={draft.name}
              onChange={(event) =>
                setDraft((prev) => ({ ...prev, name: event.target.value }))
              }
              placeholder="Enter scenario name"
              className="w-full min-w-[160px] rounded-[8px] border border-border bg-bg px-2.5 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
            />
          </div>

          <div className="flex items-center gap-2">
            <label
              htmlFor="lab-load-scenario"
              className="whitespace-nowrap text-xs font-medium text-muted"
            >
              Load
            </label>
            <select
              id="lab-load-scenario"
              aria-label="Load scenario"
              disabled={isLoadingScenarios || busy}
              value={selectedScenarioId !== null ? String(selectedScenarioId) : ''}
              onChange={(event) => handleLoadScenario(event.target.value)}
              className="min-w-[180px] cursor-pointer rounded-[8px] border border-border bg-panel2 px-2.5 py-1.5 text-xs font-medium text-text focus:border-accent focus:outline-none disabled:opacity-50"
            >
              <option value="" className="bg-panel text-text">
                New / Unsaved draft
              </option>
              {scenarios.map((sc) => (
                <option
                  key={sc.id}
                  value={String(sc.id)}
                  className="bg-panel text-text"
                >
                  {sc.name}
                </option>
              ))}
            </select>
          </div>

          <Button variant="default" disabled={busy} onClick={handleSaveScenario}>
            {isSaving ? 'Saving...' : 'Save scenario'}
          </Button>

          <Button
            variant="danger"
            disabled={selectedScenarioId === null || busy}
            onClick={handleDeleteScenario}
          >
            {isDeleting ? 'Deleting...' : 'Delete'}
          </Button>

          <Button variant="primary" disabled={busy} onClick={handleStartRun}>
            {isStarting ? 'Starting...' : 'Start run'}
          </Button>
        </div>
      </Panel>

      <div className="grid grid-cols-[1.25fr_1fr] gap-3 max-[960px]:grid-cols-1">
        <Panel title="Server pool" className="min-w-0">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse font-mono text-xs">
              <thead>
                <tr className="border-b border-border text-left text-[11px] font-normal text-muted">
                  <th className="px-1.5 py-2">Server</th>
                  <th className="px-1.5 py-2">Capacity (RPS)</th>
                  <th className="px-1.5 py-2">Weight</th>
                  <th className="px-1.5 py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {draft.servers.map((srv) => {
                  const liveMatch = isLiveTarget
                    ? liveServers.find((s) => s.server_id === srv.id)
                    : undefined
                  const isDown = liveMatch
                    ? !liveMatch.actually_up
                    : Boolean(stoppedServerIds[srv.id])
                  return (
                    <tr
                      key={srv.id}
                      data-server-row={srv.id}
                      className="border-b border-[#161a21]"
                    >
                      <td className="px-1.5 py-2 align-middle">
                        <input
                          type="text"
                          aria-label={`Server name for ${srv.id}`}
                          value={srv.name}
                          onChange={(event) =>
                            handleServerUpdate(srv.id, { name: event.target.value })
                          }
                          className="w-24 rounded border border-border bg-bg px-2 py-1 font-mono text-xs text-text focus:border-accent focus:outline-none"
                        />
                      </td>
                      <td className="px-1.5 py-2 align-middle">
                        <div className="flex min-w-[140px] items-center gap-2">
                          <input
                            type="range"
                            aria-label={`Capacity for ${srv.name}`}
                            min={20}
                            max={200}
                            step={5}
                            value={srv.capacity_rps}
                            onChange={(event) =>
                              handleServerUpdate(srv.id, {
                                capacity_rps: Number(event.target.value),
                              })
                            }
                            className="ll-slider w-full cursor-pointer"
                          />
                          <span className="w-9 text-right text-[11px] text-muted tabular-nums">
                            {srv.capacity_rps}
                          </span>
                        </div>
                      </td>
                      <td className="px-1.5 py-2 align-middle">
                        <select
                          aria-label={`Weight for ${srv.name}`}
                          value={srv.weight}
                          onChange={(event) =>
                            handleServerUpdate(srv.id, {
                              weight: Number(event.target.value),
                            })
                          }
                          className="cursor-pointer rounded-[8px] border border-border bg-panel2 px-2 py-1 font-mono text-xs text-text focus:border-accent focus:outline-none"
                        >
                          {WEIGHT_OPTIONS.map((w) => (
                            <option key={w} value={w} className="bg-panel text-text">
                              {w}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td className="px-1.5 py-2 align-middle">
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            size="sm"
                            variant={isDown ? 'primary' : 'default'}
                            onClick={() => handleToggleServerStop(srv.id)}
                          >
                            {isDown ? 'Restore' : 'Stop'}
                          </Button>
                          <Button
                            size="sm"
                            variant="danger"
                            disabled={draft.servers.length <= 1}
                            onClick={() => handleRemoveServer(srv.id)}
                          >
                            Remove
                          </Button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          <div className="mt-3 flex items-center justify-between gap-2">
            <Button
              variant="default"
              disabled={draft.servers.length >= MAX_SERVERS}
              onClick={handleAddServer}
            >
              Add server
            </Button>
            <span className="font-mono text-[11px] text-muted">
              {draft.servers.length} / {MAX_SERVERS} servers
            </span>
          </div>
        </Panel>

        <div className="flex min-w-0 flex-col gap-3">
          <Panel title="Traffic generator">
            <div className="flex flex-wrap gap-1.5">
              {PATTERN_DEFS.map((pat) => {
                const active = draft.pattern === pat.id
                return (
                  <Button
                    key={pat.id}
                    variant="default"
                    className={
                      active
                        ? 'border-accent bg-[#14233f] text-white'
                        : undefined
                    }
                    onClick={() => handleSelectPattern(pat.id)}
                  >
                    {pat.label}
                  </Button>
                )
              })}
            </div>

            <div className="mt-3 grid grid-cols-2 gap-2.5 max-[520px]:grid-cols-1">
              {activePatternDef.params.map((param) => {
                const rawVal = draft.pattern_params[param.key]
                const displayVal =
                  rawVal === undefined || rawVal === null ? '' : String(rawVal)
                const inputId = `param-${activePatternDef.id}-${param.key}`
                return (
                  <div key={param.key} className="flex flex-col gap-1">
                    <label
                      htmlFor={inputId}
                      className="font-mono text-[11px] text-muted"
                    >
                      {param.key}
                    </label>
                    <input
                      id={inputId}
                      type="number"
                      min={param.min}
                      step={param.step}
                      value={displayVal}
                      onChange={(event) =>
                        handlePatternParamChange(param.key, event.target.value)
                      }
                      className="w-full rounded-[8px] border border-border bg-bg px-2.5 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
                    />
                  </div>
                )
              })}
            </div>
          </Panel>

          <Panel title="Health checks">
            <div className="flex flex-col gap-3">
              <Slider
                label="Interval"
                value={draft.health_interval_s}
                min={1}
                max={10}
                step={1}
                unit=" s"
                onChange={(val) =>
                  setDraft((prev) => ({ ...prev, health_interval_s: val }))
                }
              />
              <Slider
                label="Failure threshold"
                value={draft.health_threshold}
                min={1}
                max={6}
                step={1}
                unit=" misses"
                onChange={(val) =>
                  setDraft((prev) => ({ ...prev, health_threshold: val }))
                }
              />
            </div>
          </Panel>

          <Panel title="Behaviour">
            <div className="flex flex-col gap-3">
              <label className="flex cursor-pointer items-center justify-between gap-3">
                <span className="text-xs text-muted">Sticky sessions</span>
                <input
                  type="checkbox"
                  aria-label="Sticky sessions"
                  checked={draft.sticky_sessions}
                  onChange={(event) =>
                    setDraft((prev) => ({
                      ...prev,
                      sticky_sessions: event.target.checked,
                    }))
                  }
                  className="h-4 w-4 cursor-pointer accent-accent"
                />
              </label>

              <label className="flex cursor-pointer items-center justify-between gap-3">
                <span className="text-xs text-muted">Connection draining</span>
                <input
                  type="checkbox"
                  aria-label="Connection draining"
                  checked={connectionDraining}
                  onChange={(event) =>
                    setConnectionDraining(event.target.checked)
                  }
                  className="h-4 w-4 cursor-pointer accent-accent"
                />
              </label>

              <div className="flex items-center justify-between gap-3">
                <label
                  htmlFor="lab-algorithm"
                  className="text-xs text-muted"
                >
                  Algorithm
                </label>
                <select
                  id="lab-algorithm"
                  aria-label="Algorithm"
                  value={draft.algorithm}
                  onChange={(event) =>
                    setDraft((prev) => ({
                      ...prev,
                      algorithm: event.target.value as AlgorithmId,
                    }))
                  }
                  className="cursor-pointer rounded-[8px] border border-border bg-panel2 px-2.5 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
                >
                  {ALGORITHM_OPTIONS.map((opt) => (
                    <option
                      key={opt.value}
                      value={opt.value}
                      className="bg-panel text-text"
                    >
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </Panel>

          <Panel title="Failure schedule">
            <div className="flex flex-wrap items-end gap-2">
              <div className="flex flex-col gap-1">
                <label
                  htmlFor="fail-server"
                  className="text-[11px] text-muted"
                >
                  Server
                </label>
                <select
                  id="fail-server"
                  aria-label="Failure server"
                  value={newFailureServerId}
                  onChange={(event) => setNewFailureServerId(event.target.value)}
                  className="cursor-pointer rounded-[8px] border border-border bg-panel2 px-2 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
                >
                  {draft.servers.map((srv) => (
                    <option
                      key={srv.id}
                      value={srv.id}
                      className="bg-panel text-text"
                    >
                      {srv.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex flex-col gap-1">
                <label htmlFor="fail-time" className="text-[11px] text-muted">
                  Time (s)
                </label>
                <input
                  id="fail-time"
                  aria-label="Failure time (s)"
                  type="number"
                  min={0}
                  step={1}
                  value={newFailureAtS}
                  onChange={(event) => setNewFailureAtS(event.target.value)}
                  className="w-20 rounded-[8px] border border-border bg-bg px-2 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
                />
              </div>

              <div className="flex flex-col gap-1">
                <label htmlFor="fail-kind" className="text-[11px] text-muted">
                  Action
                </label>
                <select
                  id="fail-kind"
                  aria-label="Failure kind"
                  value={newFailureKind}
                  onChange={(event) =>
                    setNewFailureKind(event.target.value as FailureKind)
                  }
                  className="cursor-pointer rounded-[8px] border border-border bg-panel2 px-2 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
                >
                  {FAILURE_KINDS.map((kind) => (
                    <option key={kind} value={kind} className="bg-panel text-text">
                      {kind}
                    </option>
                  ))}
                </select>
              </div>

              {newFailureKind === 'slow' ? (
                <div className="flex flex-col gap-1">
                  <label
                    htmlFor="fail-factor"
                    className="text-[11px] text-muted"
                  >
                    Factor
                  </label>
                  <input
                    id="fail-factor"
                    aria-label="Slow factor"
                    type="number"
                    min={0.1}
                    max={1}
                    step={0.1}
                    value={newFailureFactor}
                    onChange={(event) => setNewFailureFactor(event.target.value)}
                    className="w-16 rounded-[8px] border border-border bg-bg px-2 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
                  />
                </div>
              ) : null}

              <Button size="sm" variant="default" onClick={handleAddFailure}>
                Add
              </Button>
            </div>

            <div className="mt-3 max-h-36 overflow-y-auto font-mono text-[11px]">
              {draft.failures.length === 0 ? (
                <div className="border-t border-[#161a21] pt-2 text-muted">
                  No scheduled failures
                </div>
              ) : (
                draft.failures.map((ev, index) => (
                  <div
                    key={`${ev.server_id}-${ev.at_s}-${ev.kind}-${index}`}
                    className="flex items-center justify-between gap-2 border-t border-[#161a21] py-1.5 text-muted"
                  >
                    <span>
                      <b className="font-normal text-text">{ev.at_s}s</b>{' '}
                      {ev.server_id} â†’ {ev.kind}
                      {ev.kind === 'slow' ? ` (${ev.factor}x)` : ''}
                    </span>
                    <Button
                      size="sm"
                      variant="danger"
                      onClick={() => handleRemoveFailure(index)}
                    >
                      Remove
                    </Button>
                  </div>
                ))
              )}
            </div>
          </Panel>

          <Panel title="Real containers">
            <label className={`flex items-center justify-between gap-3 ${realStatus.running ? '' : 'cursor-not-allowed opacity-60'}`}>
              <span className="text-xs text-text">Real container mode</span>
              <input
                type="checkbox"
                aria-label="Real container mode"
                disabled={!realStatus.running || realRunning}
                checked={realMode}
                onChange={(e) => setRealMode(e.target.checked)}
                className={`h-4 w-4 ${realStatus.running ? 'cursor-pointer accent-accent' : 'cursor-not-allowed accent-accent'}`}
              />
            </label>
            <p className="mt-2 mb-0 font-mono text-[11px] text-muted">
              {realStatus.running ? 'Docker stack detected' : 'Docker stack not running — start it with docker compose up -d'}
            </p>
            {realMode && (
              <div className="mt-3 flex flex-col gap-2">
                <Button
                  variant="primary"
                  disabled={realRunning}
                  onClick={handleRunReal}
                >
                  {realRunning ? 'Running real test…' : 'Run real test'}
                </Button>
                {realResult && (
                  <p className="m-0 font-mono text-[11px] text-muted">
                    Accuracy: {realResult.comparison.accuracy_score.toFixed(1)}%
                  </p>
                )}
              </div>
            )}
          </Panel>
        </div>
      </div>
    </div>
  )
}
