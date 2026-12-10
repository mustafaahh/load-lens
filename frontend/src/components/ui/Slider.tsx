import { useId } from 'react'

export interface SliderProps {
  label: string
  value: number
  min: number
  max: number
  step?: number
  unit?: string
  onChange: (value: number) => void
  disabled?: boolean
  className?: string
}

export function Slider({
  label,
  value,
  min,
  max,
  step = 1,
  unit,
  onChange,
  disabled = false,
  className = '',
}: SliderProps) {
  const inputId = useId()

  return (
    <div className={`flex flex-col gap-1.5 ${className}`.trim()}>
      <div className="flex items-center justify-between gap-2">
        <label htmlFor={inputId} className="text-xs font-medium text-muted">
          {label}
        </label>
        <span className="font-mono text-xs font-medium text-text tabular-nums">
          {value}
          {unit !== undefined && unit !== '' ? (
            <span className="ml-1 text-muted">{unit}</span>
          ) : null}
        </span>
      </div>
      <input
        id={inputId}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(Number(event.target.value))}
        className="ll-slider w-full cursor-pointer disabled:cursor-not-allowed disabled:opacity-50"
      />
      <div className="flex items-center justify-between font-mono text-[11px] text-muted tabular-nums">
        <span>
          {min}
          {unit ?? ''}
        </span>
        <span>
          {max}
          {unit ?? ''}
        </span>
      </div>
    </div>
  )
}
