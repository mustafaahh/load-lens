import { useEffect, useRef, useState } from 'react'
import { ALGORITHM_OPTIONS, api, getApiUrl } from '../api/client'
import type {
  AlgorithmId,
  AutoscalePolicy,
  ScenarioConfig,
} from '../api/client'
import { Button, DataTable, Panel, Select, Slider } from '../components/ui'
import type { DataTableColumn, SelectOption } from '../components/ui'
import { useLiveStore } from '../store/liveStore'
import { useOptimizationStore } from '../store/optimizationStore'
import type { RecommendGoal } from '../store/optimizationStore'
import { useToastStore } from '../store/toastStore'

interface AutoscaleComparisonRow {
  id: 'off' | 'on'
  label: string
  p95_ms: number
  error_rate: number
}

const GOAL_OPTIONS: ReadonlyArray<SelectOption> = [
  { value: 'lowest_latency', label: 'Lowest latency' },
  { value: 'fewest_errors', label: 'Fewest errors' },
  { value: 'fairest', label: 'Fairest' },
]

const AUTOSCALE_COMPARE_COLUMNS: ReadonlyArray<
  DataTableColumn<AutoscaleComparisonRow>
> = [
  {
    key: 'label',
    header: 'Configuration',
    mono: false,
  },
  {
    key: 'p95_ms',
    header: 'p95',
    align: 'right',
    render: (row) => `${row.p95_ms.toFixed(1)} ms`,
  },
  {
    key: 'error_rate',
    header: 'Error rate',
    align: 'right',
    render: (row) => `${(row.error_rate * 100).toFixed(1)}%`,
  },
]

function getAlgorithmLabel(id: AlgorithmId): string {
  return ALGORITHM_OPTIONS.find((opt) => opt.value === id)?.label ?? id
}

function getErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message.trim()) {
    return err.message
  }
  return fallback
}

function parseAutoscalePolicy(
  basePolicy: AutoscalePolicy,
  enabled: boolean,
  scaleUpPct: number,
  scaleDownPct: number,
  cooldownRaw: string,
  minServersRaw: string,
  maxServersRaw: string,
): { policy: AutoscalePolicy | null; error: string | null } {
  if (scaleDownPct >= scaleUpPct) {
    return {
      policy: null,
      error: 'Scale down threshold must be lower than scale up threshold.',
    }
  }

  const cooldown = Number(cooldownRaw)
  if (
    cooldownRaw.trim() === '' ||
    !Number.isInteger(cooldown) ||
    cooldown < 0
  ) {
    return {
      policy: null,
      error: 'Cooldown must be a non-negative whole number of seconds.',
    }
  }

  const minServers = Number(minServersRaw)
  if (
    minServersRaw.trim() === '' ||
    !Number.isInteger(minServers) ||
    minServers < 1
  ) {
    return {
      policy: null,
      error: 'Min servers must be an integer of at least 1.',
    }
  }

  const maxServers = Number(maxServersRaw)
  if (
    maxServersRaw.trim() === '' ||
    !Number.isInteger(maxServers) ||
    maxServers < minServers
  ) {
    return {
      policy: null,
      error: 'Max servers must be an integer greater than or equal to min servers.',
    }
  }

  return {
    policy: {
      ...basePolicy,
      enabled,
      scale_up_util: scaleUpPct / 100,
      scale_down_util: scaleDownPct / 100,
      cooldown_s: cooldown,
      min_servers: minServers,
      max_servers: maxServers,
    },
    error: null,
  }
}

export function Optimization() {
  const pushToast = useToastStore((s) => s.pushToast)

  const run = useLiveStore((s) => s.run)
  const algorithm = useLiveStore((s) => s.algorithm)
  const slaTargetMs = useLiveStore((s) => s.slaTargetMs)
  const setSlaTargetMs = useLiveStore((s) => s.setSlaTargetMs)
  const applyScenarioAlgorithm = useLiveStore((s) => s.applyScenarioAlgorithm)
  const sendControl = useLiveStore((s) => s.sendControl)
  const wsStatus = useLiveStore((s) => s.wsStatus)
  const runState = useLiveStore((s) => s.runState)

  const autoscaleEnabled = useOptimizationStore((s) => s.autoscaleEnabled)
  const scaleUpPct = useOptimizationStore((s) => s.scaleUpPct)
  const scaleDownPct = useOptimizationStore((s) => s.scaleDownPct)
  const cooldownInput = useOptimizationStore((s) => s.cooldownInput)
  const minServersInput = useOptimizationStore((s) => s.minServersInput)
  const maxServersInput = useOptimizationStore((s) => s.maxServersInput)
  const autoscaleCompare = useOptimizationStore((s) => s.autoscaleCompare)

  const targetLoadInput = useOptimizationStore((s) => s.targetLoadInput)
  const capacityResult = useOptimizationStore((s) => s.capacityResult)

  const goal = useOptimizationStore((s) => s.goal)
  const recommendation = useOptimizationStore((s) => s.recommendation)
  const lastReport = useOptimizationStore((s) => s.lastReport)

  const syncFromRun = useOptimizationStore((s) => s.syncFromRun)
  const setAutoscaleEnabled = useOptimizationStore((s) => s.setAutoscaleEnabled)
  const setScaleUpPct = useOptimizationStore((s) => s.setScaleUpPct)
  const setScaleDownPct = useOptimizationStore((s) => s.setScaleDownPct)
  const setCooldownInput = useOptimizationStore((s) => s.setCooldownInput)
  const setMinServersInput = useOptimizationStore((s) => s.setMinServersInput)
  const setMaxServersInput = useOptimizationStore((s) => s.setMaxServersInput)
  const setAutoscaleCompare = useOptimizationStore((s) => s.setAutoscaleCompare)
  const setTargetLoadInput = useOptimizationStore((s) => s.setTargetLoadInput)
  const setCapacityResult = useOptimizationStore((s) => s.setCapacityResult)
  const setGoal = useOptimizationStore((s) => s.setGoal)
  const setRecommendation = useOptimizationStore((s) => s.setRecommendation)
  const setLastReport = useOptimizationStore((s) => s.setLastReport)

  const [isComparing, setIsComparing] = useState(false)
  const [compareError, setCompareError] = useState<string | null>(null)

  const [isPlanning, setIsPlanning] = useState(false)
  const [capacityError, setCapacityError] = useState<string | null>(null)

  const [isRecommending, setIsRecommending] = useState(false)
  const [recommendError, setRecommendError] = useState<string | null>(null)

  const [slaDraft, setSlaDraft] = useState<string | null>(null)
  const [isExporting, setIsExporting] = useState(false)
  const [reportError, setReportError] = useState<string | null>(null)

  const capacityReqSeq = useRef(0)

  const scenario = run?.config ?? null

  useEffect(() => {
    if (run) {
      syncFromRun(run)
    }
  }, [run, syncFromRun])

  const template = scenario?.autoscale.template
  const templateCapacity = template?.capacity_rps ?? 80

  useEffect(() => {
    const trimmed = targetLoadInput.trim()
    const targetRps = trimmed === '' ? Number.NaN : Number(trimmed)
    if (!Number.isFinite(targetRps) || targetRps < 0) {
      return
    }

    const existing = useOptimizationStore.getState().capacityResult
    if (
      existing &&
      existing.target_rps === targetRps &&
      existing.server_capacity_rps === templateCapacity
    ) {
      return
    }

    const seq = ++capacityReqSeq.current
    const timer = window.setTimeout(async () => {
      if (capacityReqSeq.current !== seq) {
        return
      }
      setIsPlanning(true)
      setCapacityError(null)
      try {
        const res = await api.planCapacity({
          target_rps: targetRps,
          template,
        })
        if (capacityReqSeq.current === seq) {
          setCapacityResult(res)
          setIsPlanning(false)
        }
      } catch (err) {
        if (capacityReqSeq.current === seq) {
          setCapacityError(
            getErrorMessage(err, 'Failed to calculate capacity plan.'),
          )
          setIsPlanning(false)
        }
      }
    }, 180)

    return () => {
      window.clearTimeout(timer)
    }
  }, [targetLoadInput, template, templateCapacity, setCapacityResult])

  const getEffectiveScenario = (): ScenarioConfig | null => {
    if (!scenario) {
      return null
    }
    const parsed = parseAutoscalePolicy(
      scenario.autoscale,
      autoscaleEnabled,
      scaleUpPct,
      scaleDownPct,
      cooldownInput,
      minServersInput,
      maxServersInput,
    )
    return parsed.policy ? { ...scenario, autoscale: parsed.policy } : scenario
  }

  const handleCompareAutoscale = async () => {
    if (!scenario) {
      return
    }
    const parsed = parseAutoscalePolicy(
      scenario.autoscale,
      autoscaleEnabled,
      scaleUpPct,
      scaleDownPct,
      cooldownInput,
      minServersInput,
      maxServersInput,
    )
    if (parsed.error || !parsed.policy) {
      setCompareError(parsed.error ?? 'Invalid auto-scaling settings.')
      return
    }

    setIsComparing(true)
    setCompareError(null)
    try {
      const offScenario: ScenarioConfig = {
        ...scenario,
        autoscale: { ...parsed.policy, enabled: false },
      }
      const onScenario: ScenarioConfig = {
        ...scenario,
        autoscale: { ...parsed.policy, enabled: true },
      }
      const [off, on] = await Promise.all([
        api.compareAlgorithms({
          scenario: offScenario,
          sla_p95_ms: slaTargetMs,
        }),
        api.compareAlgorithms({
          scenario: onScenario,
          sla_p95_ms: slaTargetMs,
        }),
      ])
      setAutoscaleCompare({ off, on })
    } catch (err) {
      setCompareError(
        getErrorMessage(err, 'Failed to compare auto-scaling configurations.'),
      )
    } finally {
      setIsComparing(false)
    }
  }

  const handleGetRecommendation = async () => {
    const effective = getEffectiveScenario()
    if (!effective) {
      return
    }
    setIsRecommending(true)
    setRecommendError(null)
    try {
      const res = await api.recommendAlgorithm({
        scenario: effective,
        goal,
      })
      setRecommendation(res)
    } catch (err) {
      setRecommendError(
        getErrorMessage(err, 'Failed to get algorithm recommendation.'),
      )
    } finally {
      setIsRecommending(false)
    }
  }

  const handleApplyRecommendation = () => {
    if (!recommendation) {
      return
    }
    const bestAlgo = recommendation.best_algorithm
    if (wsStatus === 'connected' && runState !== 'finished' && sendControl) {
      sendControl('set_algorithm', { value: bestAlgo })
    }
    applyScenarioAlgorithm(bestAlgo)
    pushToast(
      'ok',
      'Algorithm applied',
      `Set active scenario algorithm to ${getAlgorithmLabel(bestAlgo)}.`,
    )
  }

  const handleSlaChange = (raw: string) => {
    setSlaDraft(raw)
    const parsed = Number(raw)
    if (Number.isFinite(parsed) && parsed > 0) {
      setSlaTargetMs(parsed)
    }
  }

  const handleSlaBlur = () => {
    setSlaDraft(null)
  }

  const handleExportReport = async () => {
    const effective = getEffectiveScenario()
    if (!effective) {
      return
    }

    const activeSla = slaDraft !== null ? Number(slaDraft) : slaTargetMs
    if (!Number.isFinite(activeSla) || activeSla <= 0) {
      setReportError('SLA target must be a positive number in ms.')
      return
    }

    setIsExporting(true)
    setReportError(null)
    try {
      const created = await api.createReport({
        scenario: effective,
        sla_p95_ms: activeSla,
      })
      const resolvedUrl = /^https?:\/\//i.test(created.download_url)
        ? created.download_url
        : getApiUrl(created.download_url)

      const pdfResponse = await fetch(resolvedUrl)
      if (!pdfResponse.ok) {
        throw new Error(
          `Failed to download generated PDF (${pdfResponse.status}).`,
        )
      }
      const blob = await pdfResponse.blob()
      const objectUrl = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = objectUrl
      anchor.download = `${created.report_id}.pdf`
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      window.setTimeout(() => {
        URL.revokeObjectURL(objectUrl)
      }, 60_000)

      setLastReport(created)
      pushToast(
        'ok',
        'Report ready',
        `Downloaded ${created.report_id}.pdf`,
      )
    } catch (err) {
      setReportError(
        getErrorMessage(err, 'Failed to generate or download PDF report.'),
      )
    } finally {
      setIsExporting(false)
    }
  }

  const selectedAlgoLabel = getAlgorithmLabel(algorithm)
  const offEntry = autoscaleCompare?.off.results[algorithm]
  const onEntry = autoscaleCompare?.on.results[algorithm]
  const autoscaleRows: AutoscaleComparisonRow[] =
    offEntry && onEntry
      ? [
          {
            id: 'off',
            label: 'Without auto-scaling',
            p95_ms: offEntry.summary.p95_ms,
            error_rate: offEntry.summary.error_rate,
          },
          {
            id: 'on',
            label: 'With auto-scaling',
            p95_ms: onEntry.summary.p95_ms,
            error_rate: onEntry.summary.error_rate,
          },
        ]
      : []

  const parsedTargetLoad =
    targetLoadInput.trim() === '' ? Number.NaN : Number(targetLoadInput)
  const targetLoadInvalid =
    !Number.isFinite(parsedTargetLoad) || parsedTargetLoad < 0

  return (
    <div className="grid grid-cols-2 gap-3 max-[900px]:grid-cols-1">
      <div className="flex min-w-0 flex-col gap-3">
        <Panel title="Auto-scaling policy">
          <div className="flex flex-col gap-3">
            <label className="flex cursor-pointer items-center justify-between gap-3">
              <span className="text-xs font-medium text-muted">Enabled</span>
              <input
                id="opt-autoscale-enabled"
                aria-label="Enabled"
                type="checkbox"
                checked={autoscaleEnabled}
                onChange={(event) => setAutoscaleEnabled(event.target.checked)}
                className="h-4 w-4 cursor-pointer accent-accent"
              />
            </label>

            <Slider
              label="Scale up above"
              min={50}
              max={95}
              step={1}
              unit="%"
              value={scaleUpPct}
              onChange={setScaleUpPct}
            />

            <Slider
              label="Scale down below"
              min={10}
              max={50}
              step={1}
              unit="%"
              value={scaleDownPct}
              onChange={setScaleDownPct}
            />

            <div className="grid grid-cols-3 gap-2.5 max-[520px]:grid-cols-1">
              <div className="flex flex-col gap-1">
                <label
                  htmlFor="opt-cooldown"
                  className="text-[11px] font-medium text-muted"
                >
                  Cooldown (s)
                </label>
                <input
                  id="opt-cooldown"
                  aria-label="Cooldown (s)"
                  type="number"
                  min={0}
                  step={1}
                  value={cooldownInput}
                  onChange={(event) => setCooldownInput(event.target.value)}
                  className="w-full rounded-[8px] border border-border bg-bg px-2.5 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
                />
              </div>

              <div className="flex flex-col gap-1">
                <label
                  htmlFor="opt-min-servers"
                  className="text-[11px] font-medium text-muted"
                >
                  Min servers
                </label>
                <input
                  id="opt-min-servers"
                  aria-label="Min servers"
                  type="number"
                  min={1}
                  step={1}
                  value={minServersInput}
                  onChange={(event) => setMinServersInput(event.target.value)}
                  className="w-full rounded-[8px] border border-border bg-bg px-2.5 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
                />
              </div>

              <div className="flex flex-col gap-1">
                <label
                  htmlFor="opt-max-servers"
                  className="text-[11px] font-medium text-muted"
                >
                  Max servers
                </label>
                <input
                  id="opt-max-servers"
                  aria-label="Max servers"
                  type="number"
                  min={1}
                  step={1}
                  value={maxServersInput}
                  onChange={(event) => setMaxServersInput(event.target.value)}
                  className="w-full rounded-[8px] border border-border bg-bg px-2.5 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Button
                variant="primary"
                disabled={isComparing || !scenario}
                onClick={handleCompareAutoscale}
              >
                {isComparing
                  ? 'Comparing...'
                  : 'Compare with and without auto-scaling'}
              </Button>
            </div>

            {compareError ? (
              <div
                role="alert"
                className="rounded-[8px] border border-[#5a2226] bg-[#2e1214]/70 px-3 py-2 text-xs text-[#ff8a8a]"
              >
                {compareError}
              </div>
            ) : null}

            {autoscaleRows.length > 0 ? (
              <div
                data-testid="autoscale-compare-table"
                className="flex flex-col gap-1.5 pt-1"
              >
                <div className="font-mono text-[11px] text-muted">
                  Algorithm: <span className="text-text">{selectedAlgoLabel}</span>
                </div>
                <DataTable
                  columns={AUTOSCALE_COMPARE_COLUMNS}
                  rows={autoscaleRows}
                  rowKey={(row) => row.id}
                />
              </div>
            ) : null}
          </div>
        </Panel>

        <Panel title="Capacity planner">
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2.5">
              <label
                htmlFor="opt-target-load"
                className="text-xs font-medium text-muted"
              >
                Target load (req/s)
              </label>
              <input
                id="opt-target-load"
                aria-label="Target load (req/s)"
                type="number"
                min={0}
                step={25}
                value={targetLoadInput}
                onChange={(event) => {
                  setCapacityError(null)
                  setTargetLoadInput(event.target.value)
                }}
                className="w-28 rounded-[8px] border border-border bg-bg px-2.5 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
              />
            </div>

            {capacityError ? (
              <div
                role="alert"
                className="rounded-[8px] border border-[#5a2226] bg-[#2e1214]/70 px-3 py-2 text-xs text-[#ff8a8a]"
              >
                {capacityError}
              </div>
            ) : targetLoadInvalid ? (
              <p className="m-0 font-mono text-xs text-muted">
                Enter a non-negative target load in req/s.
              </p>
            ) : isPlanning && !capacityResult ? (
              <div className="h-4 w-72 animate-pulse rounded bg-panel2" />
            ) : capacityResult ? (
              <p
                data-testid="capacity-explanation"
                className={`m-0 font-mono text-xs leading-relaxed text-text ${
                  isPlanning ? 'opacity-60' : ''
                }`.trim()}
              >
                {capacityResult.explanation}
              </p>
            ) : null}
          </div>
        </Panel>
      </div>

      <div className="flex min-w-0 flex-col gap-3">
        <Panel title="Recommendation">
          <div className="flex flex-col gap-3">
            <Select
              id="opt-goal"
              label="Goal"
              value={goal}
              options={GOAL_OPTIONS}
              onChange={(val) => setGoal(val as RecommendGoal)}
            />

            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="primary"
                disabled={isRecommending || !scenario}
                onClick={handleGetRecommendation}
              >
                {isRecommending ? 'Analyzing...' : 'Get recommendation'}
              </Button>

              <Button
                variant="default"
                disabled={!recommendation}
                onClick={handleApplyRecommendation}
              >
                Apply to scenario
              </Button>
            </div>

            {recommendError ? (
              <div
                role="alert"
                className="rounded-[8px] border border-[#5a2226] bg-[#2e1214]/70 px-3 py-2 text-xs text-[#ff8a8a]"
              >
                {recommendError}
              </div>
            ) : null}

            {recommendation ? (
              <div
                data-testid="recommendation-box"
                className="rounded-[10px] border border-accent bg-[#0e1a30] p-3 text-[13px]"
              >
                <div className="font-semibold text-text">
                  Use {getAlgorithmLabel(recommendation.best_algorithm)}
                </div>
                <p className="mt-1 mb-0 font-mono text-xs leading-relaxed text-muted">
                  {recommendation.reason}
                </p>
              </div>
            ) : (
              <p className="m-0 font-mono text-xs text-muted">
                Choose an optimization goal and click Get recommendation to evaluate all 4 algorithms.
              </p>
            )}
          </div>
        </Panel>

        <Panel title="Report">
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2.5">
              <label
                htmlFor="opt-report-sla"
                className="text-xs font-medium text-muted"
              >
                SLA target (p95, ms)
              </label>
              <input
                id="opt-report-sla"
                aria-label="SLA target (p95, ms)"
                type="number"
                min={1}
                step={10}
                value={slaDraft ?? String(slaTargetMs)}
                onChange={(event) => handleSlaChange(event.target.value)}
                onBlur={handleSlaBlur}
                className="w-24 rounded-[8px] border border-border bg-bg px-2.5 py-1.5 font-mono text-xs text-text focus:border-accent focus:outline-none"
              />
              <span className="font-mono text-xs text-muted">ms</span>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <Button
                variant="primary"
                disabled={isExporting || !scenario}
                onClick={handleExportReport}
              >
                {isExporting ? 'Generating PDF...' : 'Export PDF report'}
              </Button>

              {lastReport ? (
                <a
                  href={getApiUrl(lastReport.download_url)}
                  target="_blank"
                  rel="noreferrer"
                  download={`${lastReport.report_id}.pdf`}
                  className="font-mono text-xs text-accent underline-offset-2 hover:underline"
                >
                  {lastReport.report_id}.pdf
                </a>
              ) : null}
            </div>

            {reportError ? (
              <div
                role="alert"
                className="rounded-[8px] border border-[#5a2226] bg-[#2e1214]/70 px-3 py-2 text-xs text-[#ff8a8a]"
              >
                {reportError}
              </div>
            ) : null}
          </div>
        </Panel>
      </div>
    </div>
  )
}
