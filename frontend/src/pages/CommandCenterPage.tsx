import { Panel, StatusBadge } from '../components/ui'
import { useLiveStore } from '../store/liveStore'

export function CommandCenterPage() {
  const runId = useLiveStore((s) => s.runId)
  const runState = useLiveStore((s) => s.runState)
  const wsStatus = useLiveStore((s) => s.wsStatus)
  const latestTick = useLiveStore((s) => s.latestTick)
  const ticksCount = useLiveStore((s) => s.ticksHistory.length)
  const serverCount = useLiveStore((s) => s.servers.length)
  const eventsCount = useLiveStore((s) => s.events.length)

  const badgeStatus =
    wsStatus === 'connected'
      ? 'healthy'
      : wsStatus === 'error'
        ? 'down'
        : 'degraded'

  return (
    <div className="flex flex-col gap-3">
      <Panel
        title="Command Center"
        action={<StatusBadge status={badgeStatus} label={`ws: ${wsStatus}`} />}
      >
        <p className="m-0 text-[13px] text-muted">
          Command Center dashboard placeholder. KPI cards, live SVG traffic
          topology, 60-second throughput/latency chart, server health table,
          event timeline, and request log will be wired here next.
        </p>
        <div className="mt-3 flex flex-wrap gap-4 font-mono text-[11px] text-muted">
          <span>run_id: {runId ?? '—'}</span>
          <span>state: {runState}</span>
          <span>latest_t: {latestTick ? latestTick.t : '—'}</span>
          <span>buffered_ticks: {ticksCount}</span>
          <span>servers: {serverCount}</span>
          <span>events: {eventsCount}</span>
        </div>
      </Panel>
    </div>
  )
}
