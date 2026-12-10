import { NavLink } from 'react-router-dom'
import { useLiveStore } from '../../store/liveStore'
import type { EngineHealthStatus } from '../../store/liveStore'

interface NavItem {
  to: string
  label: string
  end?: boolean
}

const NAV_ITEMS: ReadonlyArray<NavItem> = [
  { to: '/', label: 'Command Center', end: true },
  { to: '/lab', label: 'Simulation Lab' },
  { to: '/analytics', label: 'Analytics & Comparison' },
  { to: '/optimization', label: 'Optimization & Reports' },
]

const ENGINE_STATUS_COPY: Record<
  EngineHealthStatus,
  { label: string; dotClass: string; textClass: string }
> = {
  ok: {
    label: 'engine: online',
    dotClass: 'bg-ok shadow-[0_0_6px_#22c55e]',
    textClass: 'text-muted',
  },
  checking: {
    label: 'engine: checking',
    dotClass: 'bg-warn',
    textClass: 'text-muted',
  },
  offline: {
    label: 'engine: offline',
    dotClass: 'bg-danger',
    textClass: 'text-[#ff8a8a]',
  },
}

export function Sidebar() {
  const engineStatus = useLiveStore((s) => s.engineStatus)
  const statusInfo = ENGINE_STATUS_COPY[engineStatus]

  return (
    <nav
      aria-label="Primary navigation"
      className="flex flex-col gap-1 border-r border-border bg-panel px-3 py-4 max-[860px]:flex-row max-[860px]:items-center max-[860px]:overflow-x-auto max-[860px]:border-r-0 max-[860px]:border-b max-[860px]:px-3 max-[860px]:py-2.5"
    >
      <div className="flex items-center gap-2 px-2 pt-1 pb-4 font-mono text-[15px] font-bold tracking-tight text-text max-[860px]:hidden">
        <span
          aria-hidden="true"
          className="h-[10px] w-[10px] shrink-0 rounded-[3px] bg-accent shadow-[0_0_12px_#3b82f6]"
        />
        <span>LOAD LENS</span>
      </div>

      {NAV_ITEMS.map((item) => (
        <NavLink
          key={item.to}
          to={item.to}
          end={item.end}
          className={({ isActive }) =>
            `block whitespace-nowrap rounded-[8px] px-[10px] py-[9px] text-[13px] font-medium transition-colors ${
              isActive
                ? 'bg-[#14233f] text-white shadow-[inset_2px_0_0_#3b82f6]'
                : 'text-muted hover:bg-panel2 hover:text-text'
            }`
          }
        >
          {item.label}
        </NavLink>
      ))}

      <div className="mt-auto p-2 font-mono text-[11px] leading-[1.45] text-muted max-[860px]:hidden">
        <div>v1.0</div>
        <div className={`mt-0.5 flex items-center gap-1.5 ${statusInfo.textClass}`}>
          <span
            aria-hidden="true"
            className={`inline-block h-1.5 w-1.5 rounded-full ${statusInfo.dotClass}`}
          />
          <span>{statusInfo.label}</span>
        </div>
      </div>
    </nav>
  )
}
