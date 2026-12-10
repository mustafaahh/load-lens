import { useId } from 'react'
import type { ReactNode, SelectHTMLAttributes } from 'react'

export interface SelectOption {
  value: string
  label: string
  disabled?: boolean
}

export interface SelectProps
  extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'onChange'> {
  label?: string
  options?: ReadonlyArray<SelectOption>
  onChange?: (value: string) => void
  children?: ReactNode
}

export function Select({
  label,
  options,
  onChange,
  children,
  className = '',
  id,
  ...rest
}: SelectProps) {
  const generatedId = useId()
  const selectId = id ?? generatedId

  return (
    <div className="flex flex-col gap-1.5">
      {label !== undefined ? (
        <label htmlFor={selectId} className="text-xs font-medium text-muted">
          {label}
        </label>
      ) : null}
      <div className="relative">
        <select
          id={selectId}
          onChange={(event) => onChange?.(event.target.value)}
          className={`w-full cursor-pointer appearance-none rounded-lg border border-border bg-panel2 py-2 pr-9 pl-3 text-[13px] text-text transition-colors focus:border-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${className}`.trim()}
          {...rest}
        >
          {options !== undefined
            ? options.map((opt) => (
                <option
                  key={opt.value}
                  value={opt.value}
                  disabled={opt.disabled}
                  className="bg-panel text-text"
                >
                  {opt.label}
                </option>
              ))
            : children}
        </select>
        <svg
          aria-hidden="true"
          viewBox="0 0 16 16"
          fill="none"
          className="pointer-events-none absolute top-1/2 right-2.5 h-4 w-4 -translate-y-1/2 text-muted"
        >
          <path
            d="M4 6l4 4 4-4"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </div>
    </div>
  )
}
