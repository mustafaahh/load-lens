import type { ReactNode } from 'react'

export type DataTableAlign = 'left' | 'right' | 'center'

export interface DataTableColumn<T> {
  key: string
  header: ReactNode
  align?: DataTableAlign
  mono?: boolean
  width?: string
  render?: (row: T, rowIndex: number) => ReactNode
}

export interface DataTableProps<T> {
  columns: ReadonlyArray<DataTableColumn<T>>
  rows: ReadonlyArray<T>
  rowKey?: (row: T, index: number) => string | number
  emptyMessage?: string
  embedded?: boolean
  className?: string
}

const ALIGN_CLASSES: Record<DataTableAlign, string> = {
  left: 'text-left',
  right: 'text-right',
  center: 'text-center',
}

export function DataTable<T extends object>({
  columns,
  rows,
  rowKey,
  emptyMessage = 'No data available.',
  embedded = false,
  className = '',
}: DataTableProps<T>) {
  const wrapperClass = embedded
    ? 'overflow-x-auto'
    : 'overflow-x-auto rounded-panel border border-border bg-panel'
  return (
    <div className={`${wrapperClass} ${className}`.trim()}>
      <table className="w-full border-collapse text-left">
        <thead>
          <tr className="border-b border-border bg-panel2">
            {columns.map((column) => (
              <th
                key={column.key}
                style={column.width ? { width: column.width } : undefined}
                className={`px-3.5 py-2.5 text-[11px] font-semibold uppercase tracking-[0.06em] text-muted ${
                  ALIGN_CLASSES[column.align ?? 'left']
                }`}
              >
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {rows.length === 0 ? (
            <tr>
              <td
                colSpan={columns.length}
                className="px-3.5 py-6 text-center text-[13px] text-muted"
              >
                {emptyMessage}
              </td>
            </tr>
          ) : (
            rows.map((row, rowIndex) => {
              const key = rowKey ? rowKey(row, rowIndex) : rowIndex
              return (
                <tr
                  key={key}
                  className="transition-colors hover:bg-panel2/60"
                >
                  {columns.map((column) => {
                    const useMono = column.mono !== false
                    const rawValue = (row as Record<string, unknown>)[column.key]
                    const cellContent = column.render
                      ? column.render(row, rowIndex)
                      : rawValue !== undefined && rawValue !== null
                        ? String(rawValue)
                        : '—'
                    return (
                      <td
                        key={column.key}
                        className={`px-3.5 py-2.5 text-[13px] text-text ${
                          useMono ? 'font-mono tabular-nums' : 'font-sans'
                        } ${ALIGN_CLASSES[column.align ?? 'left']}`}
                      >
                        {cellContent}
                      </td>
                    )
                  })}
                </tr>
              )
            })
          )}
        </tbody>
      </table>
    </div>
  )
}
