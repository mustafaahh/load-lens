import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import type { AlgorithmId } from '../api/client'
import { ALGORITHM_META } from '../components/analytics/algorithmMeta'
import { LoadSweepChart } from '../components/analytics/LoadSweepChart'
import { Button, DataTable, Panel, StatusBadge } from '../components/ui'
import type { DataTableColumn } from '../components/ui'
import {
  getScenarioAnalysisKey,
  useAnalysisStore,
} from '../store/analysisStore'
import { useLiveStore } from '../store/liveStore'

interface ComparisonRow {
  id: AlgorithmId
  label: string
  color: string
  p95_ms: number
  error_rate: number
  avg_fairness: number
  sla_passed: boolean
}

function PanelValueSkeleton() {
  return (
    <div className="flex flex-col gap-2" aria-busy="true" aria-label="Loading">
      <div className="h-6 w-40 animate-pulse rounded bg-panel2" />
      <div className="h-3.5 w-24 animate-pulse rounded bg-panel2" />
    </div>
  )
}

function SweepChartSkeleton() {
  return (
    <div
      className="flex h-[320px] flex-col justify-between rounded-[8px] border border-border/60 bg-bg/50 p-4"
      aria-busy="true"
      aria-label="Loading sweep chart"
    >
      <div className="flex items-center justify-between">
        <div className="h-3 w-36 animate-pulse rounded bg-panel2" />
        <div className="h-3 w-20 animate-pulse rounded bg-panel2" />
      </div>
      <div className="flex h-[210px] items-end gap-3 border-b border-l border-border/80 px-4 pb-2">
        <div className="h-10 flex-1 animate-pulse rounded-t bg-panel2/80" />
        <div className="h-16 flex-1 animate-pulse rounded-t bg-panel2/80" />
        <div className="h-24 flex-1 animate-pulse rounded-t bg-panel2/80" />
        <div className="h-36 flex-1 animate-pulse rounded-t bg-panel2/80" />
        <div className="h-44 flex-1 animate-pulse rounded-t bg-panel2/80" />
        <div className="h-48 flex-1 animate-pulse rounded-t bg-panel2/80" />
      </div>
      <div className="flex flex-wrap gap-2">
        {ALGORITHM_META.map((algo) => (
          <div
            key={algo.id}
            className="h-5 w-24 animate-pulse rounded-full bg-panel2"
          />
        ))}
      </div>
    </div>
  )
}

function ComparisonTableSkeleton() {
  return (
    <div
      className="divide-y divide-border"
      aria-busy="true"
      aria-label="Loading comparison table"
    >
      <div className="grid grid-cols-5 gap-3 bg-panel2 px-3.5 py-2.5">
        <div className="h-3 w-16 rounded bg-border/80" />
        <div className="ml-auto h-3 w-8 rounded bg-border/80" />
        <div className="ml-auto h-3 w-10 rounded bg-border/80" />
        <div className="ml-auto h-3 w-12 rounded bg-border/80" />
        <div className="h-3 w-8 rounded bg-border/80" />
      </div>
      {[0, 1, 2, 3].map((idx) => (
        <div key={idx} className="grid grid-cols-5 items-center gap-3 px-3.5 py-3">
          <div className="h-3.5 w-28 animate-pulse rounded bg-panel2" />
          <div className="ml-auto h-3.5 w-14 animate-pulse rounded bg-panel2" />
          <div className="ml-auto h-3.5 w-10 animate-pulse rounded bg-panel2" />
          <div className="ml-auto h-3.5 w-10 animate-pulse rounded bg-panel2" />
          <div className="h-5 w-12 animate-pulse rounded bg-panel2" />
        </div>
      ))}
    </div>
  )
}

const COMPARISON_COLUMNS: ReadonlyArray<DataTableColumn<ComparisonRow>> = [
  {
    key: 'label',
    header: 'Algorithm',
    mono: false,
    render: (row) => (
      <span className="inline-flex items-center gap-2 font-medium">
        <span
          aria-hidden="true"
          className="h-2 w-2 shrink-0 rounded-full"
          style={{ backgroundColor: row.color }}
        />
        <span style={{ color: row.color }}>{row.label}</span>
      </span>
    ),
  },
  {
    key: 'p95_ms',
    header: 'p95',
    align: 'right',
    render: (row) => `${row.p95_ms.toFixed(1)} ms`,
  },
  {
    key: 'error_rate',
    header: 'Errors',
    align: 'right',
    render: (row) => `${(row.error_rate * 100).toFixed(1)}%`,
  },
  {
    key: 'avg_fairness',
    header: 'Fairness',
    align: 'right',
    render: (row) => row.avg_fairness.toFixed(3),
  },
  {
    key: 'sla_passed',
    header: 'SLA',
    mono: false,
    render: (row) => (
      <StatusBadge
        status={row.sla_passed ? 'healthy' : 'down'}
        label={row.sla_passed ? 'pass' : 'fail'}
      />
    ),
  },
]

export function Analytics() {
  const run = useLiveStore((s) => s.run)
  const isBootstrapping = useLiveStore((s) => s.isBootstrapping)
  const bootstrapError = useLiveStore((s) => s.error)
  const slaTargetMs = useLiveStore((s) => s.slaTargetMs)
  const setSlaTargetMs = useLiveStore((s) => s.setSlaTargetMs)

  const compareAttemptedKey = useAnalysisStore((s) => s.compareAttemptedKey)
  const compareResult = useAnalysisStore((s) => s.compareResult)
  const compareLoading = useAnalysisStore((s) => s.compareLoading)
  const compareError = useAnalysisStore((s) => s.compareError)

  const sweepAttemptedKey = useAnalysisStore((s) => s.sweepAttemptedKey)
  const sweepMinLoad = useAnalysisStore((s) => s.sweepMinLoad)
  const sweepMaxLoad = useAnalysisStore((s) => s.sweepMaxLoad)
  const sweepStep = useAnalysisStore((s) => s.sweepStep)
  const sweepResult = useAnalysisStore((s) => s.sweepResult)
  const sweepLoading = useAnalysisStore((s) => s.sweepLoading)
  const sweepError = useAnalysisStore((s) => s.sweepError)

  const runCompare = useAnalysisStore((s) => s.runCompare)
  const runSweep = useAnalysisStore((s) => s.runSweep)

  const [slaDraft, setSlaDraft] = useState<string | null>(null)
  const [minLoadInput, setMinLoadInput] = useState<string>(() =>
    String(sweepMinLoad),
  )
  const [maxLoadInput, setMaxLoadInput] = useState<string>(() =>
    String(sweepMaxLoad),
  )
  const [stepInput, setStepInput] = useState<string>(() => String(sweepStep))

  const scenario = run?.config ?? null
  const scenarioKey = scenario ? getScenarioAnalysisKey(scenario) : null

  useEffect(() => {
    if (!scenario || !scenarioKey) {
      return
    }
    if (compareAttemptedKey !== scenarioKey) {
      void runCompare(scenario, useLiveStore.getState().slaTargetMs)
    }
    if (sweepAttemptedKey !== scenarioKey) {
      const store = useAnalysisStore.getState()
      void runSweep(
        scenario,
        store.sweepMinLoad,
        store.sweepMaxLoad,
        store.sweepStep,
      )
    }
  }, [
    scenario,
    scenarioKey,
    compareAttemptedKey,
    sweepAttemptedKey,
    runCompare,
    runSweep,
  ])

  const comparisonRows: ComparisonRow[] = compareResult
    ? ALGORITHM_META.flatMap((algo) => {
        const entry = compareResult.results[algo.id]
        if (!entry) {
          return []
        }
        return [
          {
            id: algo.id,
            label: algo.label,
            color: algo.color,
            p95_ms: entry.summary.p95_ms,
            error_rate: entry.summary.error_rate,
            avg_fairness: entry.summary.avg_fairness,
            sla_passed: entry.summary.p95_ms <= slaTargetMs,
          },
        ]
      })
    : []

  let fairestRow: ComparisonRow | null = null
  let lowestP95Row: ComparisonRow | null = null
  for (const row of comparisonRows) {
    if (!fairestRow || row.avg_fairness > fairestRow.avg_fairness) {
      fairestRow = row
    }
    if (!lowestP95Row || row.p95_ms < lowestP95Row.p95_ms) {
      lowestP95Row = row
    }
  }
  const slaPassingCount = comparisonRows.filter((row) => row.sla_passed).length

  const awaitingScenario = scenario === null && isBootstrapping
  const showCompareSkeleton =
    awaitingScenario ||
    compareLoading ||
    (scenarioKey !== null &&
      compareAttemptedKey !== scenarioKey &&
      !compareError)
  const showSweepSkeleton =
    awaitingScenario ||
    sweepLoading ||
    (scenarioKey !== null && sweepAttemptedKey !== scenarioKey && !sweepError)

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

  const handleRunSweep = (event?: FormEvent) => {
    event?.preventDefault()
    if (!scenario) {
      return
    }
    const minVal = minLoadInput.trim() === '' ? Number.NaN : Number(minLoadInput)
    const maxVal = maxLoadInput.trim() === '' ? Number.NaN : Number(maxLoadInput)
    const stepVal = stepInput.trim() === '' ? Number.NaN : Number(stepInput)
    void runSweep(scenario, minVal, maxVal, stepVal, { force: true })
  }

  const [realResult] = useState<any>(() => {
    try {
      const raw = localStorage.getItem('loadlens:lastRealTest')
      return raw ? JSON.parse(raw) : null
    } catch {
      return null
    }
  })
  const handleRetryCompare = () => {
    if (!scenario) {
      return
    }
    void runCompare(scenario, slaTargetMs, { force: true })
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-3 gap-3 max-[860px]:grid-cols-2 max-[560px]:grid-cols-1">
        <Panel title="Fairest algorithm" className="min-w-0">
          {showCompareSkeleton ? (
            <PanelValueSkeleton />
          ) : fairestRow ? (
            <div className="flex flex-col gap-1">
              <div
                className="font-mono text-xl font-semibold leading-tight"
                style={{ color: fairestRow.color }}
              >
                {fairestRow.label}
              </div>
              <div className="font-mono text-[11px] text-muted tabular-nums">
                Fairness {fairestRow.avg_fairness.toFixed(3)}
              </div>
            </div>
          ) : (
            <div className="flex flex-col gap-1">
              <div className="font-mono text-xl font-semibold text-muted">â€”</div>
              <div className="font-mono text-[11px] text-muted">
                {compareError ? 'Comparison unavailable' : 'No scenario data'}
              </div>
            </div>
          )}
        </Panel>

        <Panel title="Lowest p95 now" className="min-w-0">
          {showCompareSkeleton ? (
            <PanelValueSkeleton />
          ) : lowestP95Row ? (
            <div className="flex flex-col gap-1">
              <div
                className="font-mono text-xl font-semibold leading-tight"
                style={{ color: lowestP95Row.color }}
              >
                {lowestP95Row.label}
              </div>
              <div className="font-mono text-[11px] text-muted tabular-nums">
                {lowestP95Row.p95_ms.toFixed(1)} ms p95
              </div>
            </div>
          ) : (
            <div className="flex flex-col gap-1">
              <div className="font-mono text-xl font-semibold text-muted">â€”</div>
              <div className="font-mono text-[11px] text-muted">
                {compareError ? 'Comparison unavailable' : 'No scenario data'}
              </div>
            </div>
          )}
        </Panel>

        <Panel
          title="SLA target (p95, ms)"
          className="min-w-0 max-[860px]:col-span-2 max-[560px]:col-span-1"
        >
          <div className="flex flex-wrap items-center gap-2.5">
            <input
              id="analytics-sla-target"
              aria-label="SLA target (p95, ms)"
              type="number"
              min={1}
              step={10}
              value={slaDraft ?? String(slaTargetMs)}
              onChange={(event) => handleSlaChange(event.target.value)}
              onBlur={handleSlaBlur}
              className="w-24 rounded-[8px] border border-border bg-bg px-2.5 py-1.5 font-mono text-sm text-text focus:border-accent focus:outline-none"
            />
            <span className="font-mono text-xs text-muted">ms</span>
            {showCompareSkeleton ? (
              <span className="h-4 w-20 animate-pulse rounded bg-panel2" />
            ) : comparisonRows.length > 0 ? (
              <span
                data-testid="sla-pass-summary"
                className="font-mono text-xs text-muted tabular-nums"
              >
                {slaPassingCount} of {comparisonRows.length} pass
              </span>
            ) : (
              <span className="font-mono text-xs text-muted">â€”</span>
            )}
          </div>
        </Panel>
      </div>

      <div className="grid grid-cols-[1.35fr_1fr] gap-3 max-[1024px]:grid-cols-1">
        <Panel
          title="Load sweep: p95 latency as load increases (ms)"
          className="min-w-0"
        >
          <form
            noValidate
            onSubmit={handleRunSweep}
            className="mb-3 flex flex-wrap items-end gap-2.5 border-b border-border pb-3"
          >
            <div className="flex flex-col gap-1">
              <label
                htmlFor="sweep-min-load"
                className="font-mono text-[11px] text-muted"
              >
                Min load (RPS)
              </label>
              <input
                id="sweep-min-load"
                aria-label="Min load (RPS)"
                type="number"
                min={0}
                step="any"
                value={minLoadInput}
                onChange={(event) => setMinLoadInput(event.target.value)}
                className="w-24 rounded-[8px] border border-border bg-bg px-2 py-1 font-mono text-xs text-text focus:border-accent focus:outline-none"
              />
            </div>

            <div className="flex flex-col gap-1">
              <label
                htmlFor="sweep-max-load"
                className="font-mono text-[11px] text-muted"
              >
                Max load (RPS)
              </label>
              <input
                id="sweep-max-load"
                aria-label="Max load (RPS)"
                type="number"
                min={0}
                step="any"
                value={maxLoadInput}
                onChange={(event) => setMaxLoadInput(event.target.value)}
                className="w-24 rounded-[8px] border border-border bg-bg px-2 py-1 font-mono text-xs text-text focus:border-accent focus:outline-none"
              />
            </div>

            <div className="flex flex-col gap-1">
              <label
                htmlFor="sweep-step"
                className="font-mono text-[11px] text-muted"
              >
                Step (RPS)
              </label>
              <input
                id="sweep-step"
                aria-label="Step (RPS)"
                type="number"
                min={1}
                step="any"
                value={stepInput}
                onChange={(event) => setStepInput(event.target.value)}
                className="w-20 rounded-[8px] border border-border bg-bg px-2 py-1 font-mono text-xs text-text focus:border-accent focus:outline-none"
              />
            </div>

            <Button
              type="submit"
              size="sm"
              variant="primary"
              disabled={sweepLoading || !scenario}
            >
              {sweepLoading ? 'Running...' : 'Run sweep'}
            </Button>
          </form>

          {sweepError ? (
            <div
              role="alert"
              className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-[8px] border border-[#5a2226] bg-[#2e1214]/70 px-3 py-2 text-xs text-[#ff8a8a]"
            >
              <span>{sweepError}</span>
              <Button
                size="sm"
                disabled={sweepLoading || !scenario}
                onClick={() => handleRunSweep()}
              >
                Retry
              </Button>
            </div>
          ) : null}

          {showSweepSkeleton ? (
            <SweepChartSkeleton />
          ) : sweepResult ? (
            <LoadSweepChart sweep={sweepResult} />
          ) : (
            <div className="flex h-[280px] items-center justify-center font-mono text-xs text-muted">
              {sweepError
                ? 'Adjust the sweep range or retry to generate the load curve.'
                : bootstrapError ?? 'Waiting for an active scenario...'}
            </div>
          )}
        </Panel>

        <Panel
          title="Algorithm comparison at current load"
          className="min-w-0"
          bodyClassName={compareError ? 'p-4' : 'p-0'}
        >
          {compareError ? (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-2 rounded-[8px] border border-[#5a2226] bg-[#2e1214]/70 px-3 py-2.5 text-xs text-[#ff8a8a]"
            >
              <span>{compareError}</span>
              <Button
                size="sm"
                disabled={compareLoading || !scenario}
                onClick={handleRetryCompare}
              >
                Retry
              </Button>
            </div>
          ) : showCompareSkeleton ? (
            <ComparisonTableSkeleton />
          ) : (
            <DataTable
              embedded
              columns={COMPARISON_COLUMNS}
              rows={comparisonRows}
              rowKey={(row) => row.id}
              emptyMessage={
                bootstrapError ?? 'Waiting for an active scenario...'
              }
            />
          )}
        </Panel>
      </div>

      <Panel title="Simulator vs real" className="min-w-0">
        {realResult ? (
          <div className="flex flex-col gap-3">
            <div className="flex items-baseline gap-2">
              <span className="font-mono text-[28px] font-medium text-accent">
                {realResult.comparison.accuracy_score.toFixed(1)}%
              </span>
              <span className="text-[12px] text-muted">accuracy</span>
            </div>
            <DataTable
              columns={[
                { key: 'metric', header: 'Metric' },
                { key: 'sim', header: 'Simulator' },
                { key: 'real', header: 'Real' },
              ]}
              rows={[
                {
                  id: 'p95',
                  metric: 'p95 (ms)',
                  sim: realResult.simulator.p95_ms.toFixed(1),
                  real: realResult.real.p95_ms.toFixed(1),
                },
                {
                  id: 'err',
                  metric: 'Error rate',
                  sim: (realResult.simulator.error_rate * 100).toFixed(2) + '%',
                  real: (realResult.real.error_rate * 100).toFixed(2) + '%',
                },
              ]}
              rowKey={(r) => String(r.id)}
            />
            <p className="m-0 text-[11px] text-muted">
              Traffic share differs by {realResult.comparison.traffic_share_diff_pct.toFixed(1)} pts · p95 by {realResult.comparison.p95_rel_diff_pct.toFixed(1)}%
            </p>
          </div>
        ) : (
          <p className="m-0 text-[13px] text-muted">
            Run the real container test from the Simulation Lab to compare
          </p>
        )}
      </Panel>
    </div>
  )
}
