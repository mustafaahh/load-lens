import type { ReactNode } from 'react'

export interface PanelProps {
  title?: ReactNode
  action?: ReactNode
  children: ReactNode
  className?: string
  bodyClassName?: string
}

export function Panel({
  title,
  action,
  children,
  className = '',
  bodyClassName = '',
}: PanelProps) {
  return (
    <section
      className={`rounded-panel border border-border bg-panel ${className}`.trim()}
    >
      {title !== undefined || action !== undefined ? (
        <header className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
          {title !== undefined ? (
            <h2 className="text-[13px] font-semibold tracking-[-0.01em] text-text">
              {title}
            </h2>
          ) : (
            <span />
          )}
          {action !== undefined ? (
            <div className="flex items-center gap-2">{action}</div>
          ) : null}
        </header>
      ) : null}
      <div className={`p-4 ${bodyClassName}`.trim()}>{children}</div>
    </section>
  )
}
