import { ALGORITHM_OPTIONS } from '../../api/client'
import type { AlgorithmId } from '../../api/client'
import {
  createAndConnectRun,
  useLiveStore,
} from '../../store/liveStore'
import type { ControlSender, SimulationSpeed } from '../../store/liveStore'
import { Button } from '../ui/Button'
import type { ToastVariant } from '../ui/Toast'

export interface TopBarProps {
  title: string
  subtitle: string
  sendControl: ControlSender
  onNotify: (variant: ToastVariant, title: string, message: string) => void
}

function formatUptime(totalSeconds: number): string {
  const clamped = Math.max(0, Math.floor(totalSeconds))
  const mins = Math.floor(clamped / 60)
  const secs = clamped % 60
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

export function TopBar({
  title,
  subtitle,
  sendControl,
  onNotify,
}: TopBarProps) {
  const run = useLiveStore((s) => s.run)
  const scenarioName = useLiveStore((s) => s.scenarioName)
  const algorithm = useLiveStore((s) => s.algorithm)
  const mode = useLiveStore((s) => s.mode)
  const speed = useLiveStore((s) => s.speed)
  const runState = useLiveStore((s) => s.runState)
  const wsStatus = useLiveStore((s) => s.wsStatus)
  const isBootstrapping = useLiveStore((s) => s.isBootstrapping)
  const latestTick = useLiveStore((s) => s.latestTick)
  const servers = useLiveStore((s) => s.servers)

  const uptimeSeconds = latestTick !== null ? latestTick.t + 1 : 0
  const isConnected = wsStatus === 'connected'
  const canControl = isConnected && runState !== 'finished'
  const isPaused = runState === 'paused'

  let statusLabel = 'Connecting'
  let dotClass = 'bg-warn'
  if (runState === 'finished') {
    statusLabel = 'Finished'
    dotClass = 'bg-accent'
  } else if (wsStatus === 'reconnecting') {
    statusLabel = 'Reconnecting'
    dotClass = 'bg-warn'
  } else if (wsStatus === 'error' || (wsStatus === 'disconnected' && run !== null)) {
    statusLabel = 'Disconnected'
    dotClass = 'bg-danger'
  } else if (isPaused) {
    statusLabel = 'Paused'
    dotClass = 'bg-muted'
  } else if (runState === 'running' && isConnected) {
    statusLabel = 'Running'
    dotClass = 'bg-ok shadow-[0_0_8px_#22c55e]'
  }

  const handleAlgorithmChange = (value: string) => {
    sendControl('set_algorithm', { value: value as AlgorithmId })
  }

  const handleTogglePause = () => {
    sendControl(isPaused ? 'resume' : 'pause')
  }

  const handleInjectFailure = () => {
    const activeServers = servers.filter((srv) => srv.actually_up)
    if (activeServers.length === 0) {
      onNotify(
        'warn',
        'No active servers',
        'All servers in the pool are currently down.',
      )
      return
    }
    const index = (latestTick?.t ?? 0) % activeServers.length
    const target = activeServers[index]
    const sent = sendControl('inject_failure', {
      server_id: target.server_id,
      kind: 'down',
    })
    if (sent) {
      onNotify(
        'warn',
        'Failure injected',
        `Queued down event for ${target.server_id}.`,
      )
    }
  }

  const handleReset = () => {
    if (canControl) {
      sendControl('reset')
      return
    }
    void createAndConnectRun({ scenarioId: run?.scenario_id })
  }

  const handleSpeedChange = (value: string) => {
    const nextSpeed = Number(value) as SimulationSpeed
    sendControl('set_speed', { value: nextSpeed })
  }

  return (
    <header className="flex flex-wrap items-center gap-[10px] border-b border-border bg-panel px-[18px] py-[10px]">
      <div className="flex flex-col leading-[1.25]">
        <h1 className="m-0 text-[15px] font-semibold text-text">{title}</h1>
        <span className="text-[11px] text-muted">{subtitle}</span>
      </div>

      <div className="flex-1" />

      <div
        aria-label="Simulation controls strip"
        className="flex flex-wrap overflow-hidden rounded-[10px] border border-border bg-bg"
      >
        <div className="flex min-w-[92px] flex-col border-r border-border px-[14px] py-[6px]">
          <span className="text-[10px] text-muted">Scenario</span>
          <b className="font-mono text-[12px] font-medium text-text">
            {scenarioName}
          </b>
        </div>

        <div className="flex min-w-[92px] flex-col border-r border-border px-[14px] py-[6px]">
          <label htmlFor="topbar-algorithm" className="text-[10px] text-muted">
            Algorithm
          </label>
          <div className="relative flex items-center">
            <select
              id="topbar-algorithm"
              aria-label="Algorithm"
              value={algorithm}
              disabled={!canControl}
              onChange={(event) => handleAlgorithmChange(event.target.value)}
              className="cursor-pointer appearance-none border-0 bg-transparent pr-4 font-mono text-[12px] font-medium text-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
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
            <svg
              aria-hidden="true"
              viewBox="0 0 12 12"
              fill="none"
              className="pointer-events-none absolute right-0 h-3 w-3 text-accent/80"
            >
              <path
                d="M3 4.5L6 7.5L9 4.5"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </div>
        </div>

        <div className="flex min-w-[92px] flex-col border-r border-border px-[14px] py-[6px]">
          <span className="text-[10px] text-muted">Mode</span>
          <b className="font-mono text-[12px] font-medium text-text">{mode}</b>
        </div>

        <div className="flex min-w-[92px] flex-col px-[14px] py-[6px]">
          <span className="text-[10px] text-muted">Uptime</span>
          <b
            data-testid="topbar-uptime"
            className="font-mono text-[12px] font-medium text-text tabular-nums"
          >
            {formatUptime(uptimeSeconds)}
          </b>
        </div>
      </div>

      <span className="flex items-center font-mono text-[12px] font-medium text-text">
        <span
          aria-hidden="true"
          className={`mr-[6px] inline-block h-[7px] w-[7px] rounded-full ${dotClass}`}
        />
        <b>{statusLabel}</b>
      </span>

      <Button
        variant="primary"
        disabled={!canControl}
        onClick={handleTogglePause}
      >
        {isPaused ? 'Resume' : 'Pause'}
      </Button>

      <Button
        variant="danger"
        disabled={!canControl || servers.length === 0}
        onClick={handleInjectFailure}
      >
        Inject failure
      </Button>

      <Button
        variant="default"
        disabled={isBootstrapping}
        onClick={handleReset}
      >
        Reset
      </Button>

      <select
        aria-label="Simulation speed"
        value={speed}
        disabled={!canControl}
        onChange={(event) => handleSpeedChange(event.target.value)}
        className="cursor-pointer rounded-[8px] border border-border bg-panel2 px-[11px] py-[6px] text-xs font-medium text-text transition-[filter,opacity] hover:brightness-115 focus:border-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
      >
        <option value={1} className="bg-panel text-text">
          1x
        </option>
        <option value={2} className="bg-panel text-text">
          2x
        </option>
        <option value={4} className="bg-panel text-text">
          4x
        </option>
      </select>
    </header>
  )
}
