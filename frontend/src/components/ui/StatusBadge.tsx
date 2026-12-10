export type HealthStatus = 'healthy' | 'degraded' | 'down'

export interface StatusBadgeProps {
  status: HealthStatus
  label?: string
  className?: string
}

const STATUS_STYLES: Record<
  HealthStatus,
  { badge: string; dot: string; defaultLabel: string }
> = {
  healthy: {
    badge: 'border-ok/25 bg-[#0f2a1a] text-ok',
    dot: 'bg-ok',
    defaultLabel: 'healthy',
  },
  degraded: {
    badge: 'border-warn/25 bg-[#2e2410] text-warn',
    dot: 'bg-warn',
    defaultLabel: 'degraded',
  },
  down: {
    badge: 'border-danger/25 bg-[#2e1214] text-danger',
    dot: 'bg-danger',
    defaultLabel: 'down',
  },
}

export function StatusBadge({
  status,
  label,
  className = '',
}: StatusBadgeProps) {
  const style = STATUS_STYLES[status]
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-[6px] border px-[7px] py-[2px] font-mono text-[11px] leading-4 font-medium ${style.badge} ${className}`.trim()}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${style.dot}`} />
      <span>{label ?? style.defaultLabel}</span>
    </span>
  )
}
