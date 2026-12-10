import { useState } from 'react'
import { ALGORITHM_OPTIONS } from '../api/client'
import type { SampleRequestItem, ServerLiveStat } from '../api/client'
import { LiveMetricsChart } from '../components/command/LiveMetricsChart'
import { TrafficTopology } from '../components/command/TrafficTopology'
import { DataTable, MetricCard, Panel, StatusBadge } from '../components/ui'
import type { DataTableColumn, HealthStatus } from '../components/ui'
import { useLiveStore } from '../store/liveStore'

function formatSimTimestamp(seconds: number): string {
  const clamped = Math.max(0, Math.floor(seconds))
  const mins = Math.floor(clamped / 60)
  const secs = clamped % 60
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

function getServerHealthStatus(srv: ServerLiveStat): HealthStatus {
  if (!srv.actually_up) {
    return 'down'
  }
  if (srv.utilization > 1 || !srv.healthy) {
    return 'degraded'
  }
  return 'healthy'
}

const SERVER_COLUMNS: ReadonlyArray<DataTableColumn<ServerLiveStat>> = [
  { key: 'name', header: 'Server' },
  {
    key: 'utilization',
    header: 'Load',
    mono: false,
    render: (srv) => {
      const pct = srv.actually_up ? Math.min(100, srv.utilization * 100) : 0
      const barColor = srv.utilization > 1 ? '#f59e0b' : '#3b82f6'
      return (
        <div
          title={`${Math.round(srv.utilization * 100)}%`}
          className="h-[6px] min-w-[60px] overflow-hidden rounded-[4px] bg-border"
        >
          <div
            className="h-full transition-[width] duration-500"
            style={{ width: `${pct}%`, backgroundColor: barColor }}
          />
        </div>
      )
    },
  },
  {
    key: 'traffic_share',
    header: 'Share',
    align: 'right',
    render: (srv) => `${Math.round(srv.traffic_share * 100)}%`,
  },
  {
    key: 'status',
    header: 'Status',
    mono: false,
    render: (srv) => <StatusBadge status={getServerHealthStatus(srv)} />,
  },
]

const REQUEST_COLUMNS: ReadonlyArray<DataTableColumn<SampleRequestItem>> = [
  { key: 'request_id', header: 'Request' },
  { key: 'client_ip', header: 'Client' },
  { key: 'server_id', header: 'Routed to' },
  {
    key: 'latency_ms',
    header: 'Time',
    align: 'right',
    render: (req) => `${req.latency_ms.toFixed(1)} ms`,
  },
]

export function CommandCenter() {
  const latestTick = useLiveStore((s) => s.latestTick)
  const ticksHistory = useLiveStore((s) => s.ticksHistory)
  const servers = useLiveStore((s) => s.servers)
  const events = useLiveStore((s) => s.events)
  const sampleRequests = useLiveStore((s) => s.sampleRequests)
  const algorithm = useLiveStore((s) => s.algorithm)
  const runState = useLiveStore((s) => s.runState)
  const slaTargetMs = useLiveStore((s) => s.slaTargetMs)
  const setSlaTargetMs = useLiveStore((s) => s.setSlaTargetMs)

  const [slaDraft, setSlaDraft] = useState<string | null>(null)

  const algorithmLabel =
    ALGORITHM_OPTIONS.find((opt) => opt.value === algorithm)?.label ?? algorithm

  const healthyCount = servers.filter(
    (srv) => srv.actually_up && srv.healthy,
  ).length

  const p95Breached =
    latestTick !== null && latestTick.p95_ms > slaTargetMs

  const errorElevated =
    latestTick !== null && latestTick.error_rate > 0.01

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

  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-4 gap-3 max-[860px]:grid-cols-2">
        <MetricCard
          surface="panel"
          label="Requests / sec"
          value={latestTick !== null ? Math.round(latestTick.served_rps) : '—'}
          unit="req/s"
          subtext={
            latestTick !== null
              ? `offered ${Math.round(latestTick.offered_rps)} req/s`
              : 'waiting for ticks'
          }
        />

        <MetricCard
          surface="panel"
          label="p95 latency"
          value={latestTick !== null ? Math.round(latestTick.p95_ms) : '—'}
          unit="ms"
          tone={p95Breached ? 'danger' : 'default'}
          subtext={
            <span className="inline-flex flex-wrap items-center gap-1.5">
              <span className={p95Breached ? 'text-danger' : 'text-muted'}>
                {latestTick !== null
                  ? p95Breached
                    ? 'SLA breached'
                    : 'within SLA'
                  : 'waiting for ticks'}
              </span>
              <span aria-hidden="true" className="text-border">
                ·
              </span>
              <label htmlFor="cc-sla-target" className="text-muted">
                SLA
              </label>
              <input
                id="cc-sla-target"
                type="number"
                min={1}
                step={10}
                value={slaDraft ?? String(slaTargetMs)}
                onChange={(event) => handleSlaChange(event.target.value)}
                onBlur={handleSlaBlur}
                aria-label="SLA target (ms)"
                className="w-14 rounded border border-border bg-bg px-1.5 py-0.5 font-mono text-[11px] text-text focus:border-accent focus:outline-none"
              />
              <span className="text-muted">ms</span>
            </span>
          }
        />

        <MetricCard
          surface="panel"
          label="Error rate"
          value={
            latestTick !== null ? (latestTick.error_rate * 100).toFixed(1) : '—'
          }
          unit="%"
          tone={errorElevated ? 'danger' : 'default'}
          subtext={
            latestTick !== null
              ? errorElevated
                ? 'servers saturated'
                : 'no saturation'
              : 'waiting for ticks'
          }
        />

        <MetricCard
          surface="panel"
          label="Healthy servers"
          value={servers.length > 0 ? healthyCount : '—'}
          unit={servers.length > 0 ? `/ ${servers.length}` : undefined}
          tone={
            servers.length > 0 && healthyCount < servers.length
              ? 'warn'
              : 'default'
          }
          subtext={algorithmLabel}
        />
      </div>

      <div className="grid grid-cols-[1.5fr_1fr] gap-3 max-[860px]:grid-cols-1">
        <Panel title="Live traffic topology" className="min-w-0">
          <TrafficTopology
            servers={servers}
            algorithmLabel={algorithmLabel}
            isRunning={runState === 'running'}
          />
        </Panel>

        <Panel title="Event timeline" className="min-w-0">
          <div
            data-testid="event-timeline"
            className="max-h-[300px] overflow-y-auto font-mono text-[11px]"
          >
            {events.length === 0 ? (
              <div className="border-b border-[#161a21] py-1 text-muted">
                No events yet
              </div>
            ) : (
              events.map((ev) => (
                <div
                  key={ev.id}
                  className="border-b border-[#161a21] py-1 text-muted"
                >
                  <b className="mr-2 font-normal text-text">
                    {formatSimTimestamp(ev.t)}
                  </b>{' '}
                  <span>{ev.message}</span>
                </div>
              ))
            )}
          </div>
        </Panel>
      </div>

      <div className="grid grid-cols-[1.5fr_1fr] gap-3 max-[860px]:grid-cols-1">
        <Panel
          title="Throughput (blue) and p95 latency (white), last 60 s"
          className="min-w-0"
        >
          <LiveMetricsChart ticks={ticksHistory} />
        </Panel>

        <Panel
          title="Server health"
          className="min-w-0"
          bodyClassName="p-0"
        >
          <DataTable
            embedded
            columns={SERVER_COLUMNS}
            rows={servers}
            rowKey={(srv) => srv.server_id}
            emptyMessage="No servers in pool."
          />
        </Panel>
      </div>

      <Panel title="Live request log" className="min-w-0" bodyClassName="p-0">
        <DataTable
          embedded
          columns={REQUEST_COLUMNS}
          rows={sampleRequests.slice(0, 5)}
          rowKey={(req) => req.request_id}
          emptyMessage="Waiting for sample requests..."
        />
      </Panel>
    </div>
  )
}
