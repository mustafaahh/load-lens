import type { ReactNode } from 'react'

export type ToastVariant = 'info' | 'ok' | 'warn' | 'danger'

export interface ToastProps {
  title?: string
  message: ReactNode
  variant?: ToastVariant
  onClose?: () => void
  className?: string
}

export interface ToastItem extends ToastProps {
  id: string
}

const VARIANT_STYLES: Record<
  ToastVariant,
  { border: string; dot: string; title: string }
> = {
  info: {
    border: 'border-accent/40',
    dot: 'bg-accent',
    title: 'text-accent',
  },
  ok: {
    border: 'border-ok/40',
    dot: 'bg-ok',
    title: 'text-ok',
  },
  warn: {
    border: 'border-warn/40',
    dot: 'bg-warn',
    title: 'text-warn',
  },
  danger: {
    border: 'border-danger/40',
    dot: 'bg-danger',
    title: 'text-danger',
  },
}

export function Toast({
  title,
  message,
  variant = 'info',
  onClose,
  className = '',
}: ToastProps) {
  const styles = VARIANT_STYLES[variant]

  return (
    <div
      role="status"
      className={`flex items-start gap-3 rounded-panel border bg-panel2 px-4 py-3 shadow-lg ${styles.border} ${className}`.trim()}
    >
      <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${styles.dot}`} />
      <div className="min-w-0 flex-1">
        {title !== undefined ? (
          <div className={`text-xs font-semibold ${styles.title}`}>{title}</div>
        ) : null}
        <div className="text-[13px] text-text">{message}</div>
      </div>
      {onClose !== undefined ? (
        <button
          type="button"
          onClick={onClose}
          aria-label="Dismiss notification"
          className="cursor-pointer rounded p-0.5 text-muted transition-colors hover:bg-border/60 hover:text-text"
        >
          <svg viewBox="0 0 16 16" fill="none" className="h-3.5 w-3.5">
            <path
              d="M4 4l8 8M12 4l-8 8"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
            />
          </svg>
        </button>
      ) : null}
    </div>
  )
}

export interface ToastContainerProps {
  items: ReadonlyArray<ToastItem>
  onDismiss: (id: string) => void
}

export function ToastContainer({ items, onDismiss }: ToastContainerProps) {
  if (items.length === 0) {
    return null
  }
  return (
    <div className="fixed right-5 bottom-5 z-50 flex w-80 max-w-[calc(100vw-2.5rem)] flex-col gap-2">
      {items.map((item) => (
        <Toast
          key={item.id}
          title={item.title}
          message={item.message}
          variant={item.variant}
          onClose={() => onDismiss(item.id)}
        />
      ))}
    </div>
  )
}
