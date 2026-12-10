import type { ReactNode } from 'react'

export type MetricTone = 'default' | 'accent' | 'ok' | 'warn' | 'danger'
export type MetricSurface = 'panel' | 'panel2'

export interface MetricCardProps {
  label: string
  value: string | number
  unit?: string
  subtext?: ReactNode
  tone?: MetricTone
  surface?: MetricSurface
  className?: string
}

const TONE_VALUE_CLASSES: Record<MetricTone, string> = {
  default: 'text-text',
  accent: 'text-accent',
  ok: 'text-ok',
  warn: 'text-warn',
  danger: 'text-danger',
}

const SURFACE_CLASSES: Record<MetricSurface, string> = {
  panel: 'bg-panel',
  panel2: 'bg-panel2',
}

export function MetricCard({
  label,
  value,
  unit,
  subtext,
  tone = 'default',
  surface = 'panel2',
  className = '',
}: MetricCardProps) {
  return (
    <div
      className={`flex flex-col gap-1.5 rounded-panel border border-border p-[14px] ${SURFACE_CLASSES[surface]} ${className}`.trim()}
    >
      <span className="text-[11px] font-medium uppercase tracking-[0.06em] text-muted">
        {label}
      </span>
      <div className="flex items-baseline gap-1.5">
        <span
          className={`font-mono text-2xl font-semibold leading-none tracking-tight tabular-nums ${TONE_VALUE_CLASSES[tone]}`}
        >
          {value}
        </span>
        {unit !== undefined && unit !== '' ? (
          <span className="font-mono text-xs text-muted">{unit}</span>
        ) : null}
      </div>
      {subtext !== undefined ? (
        <div className="font-mono text-[11px] text-muted tabular-nums">
          {subtext}
        </div>
      ) : null}
    </div>
  )
}
