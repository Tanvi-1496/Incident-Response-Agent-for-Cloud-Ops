import type { ReactNode } from "react";
import { cn } from "@/lib/cn";
import { EmptyState, ErrorState, Skeleton } from "./States";

export interface Column<T> {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  className?: string;
  /** Right-align numeric columns. */
  numeric?: boolean;
}

interface DataTableProps<T> {
  columns: Column<T>[];
  rows: T[] | undefined;
  rowKey: (row: T) => string;
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  empty: { title: string; description: ReactNode; action?: ReactNode };
  onRowClick?: (row: T) => void;
  caption: string;
  className?: string;
}

export function DataTable<T>({
  columns, rows, rowKey, loading, error, onRetry, empty, onRowClick, caption, className,
}: DataTableProps<T>) {
  if (error) return <ErrorState error={error} onRetry={onRetry} />;
  return (
    <div className={cn("min-w-0 overflow-auto", className)}>
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="sticky top-0 z-10 bg-surface-2">
          <tr>
            {columns.map((c) => (
              <th
                key={c.key}
                scope="col"
                className={cn("label-micro h-8 px-3 text-left font-normal", c.numeric && "text-right", c.className)}
              >
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {loading &&
            Array.from({ length: 5 }, (_, i) => (
              <tr key={`sk-${i}`} className="border-b border-line">
                {columns.map((c) => (
                  <td key={c.key} className="h-9 px-3">
                    <Skeleton className="h-3 w-full max-w-40" />
                  </td>
                ))}
              </tr>
            ))}
          {!loading &&
            rows?.map((row) => (
              <tr
                key={rowKey(row)}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                onKeyDown={
                  onRowClick
                    ? (e) => {
                        if (e.key === "Enter") onRowClick(row);
                      }
                    : undefined
                }
                tabIndex={onRowClick ? 0 : undefined}
                className={cn(
                  "border-b border-line",
                  onRowClick && "cursor-pointer hover:bg-surface-2 focus-visible:bg-surface-2",
                )}
              >
                {columns.map((c) => (
                  <td key={c.key} className={cn("h-9 px-3 align-middle", c.numeric && "text-right font-mono tabular-nums", c.className)}>
                    {c.cell(row)}
                  </td>
                ))}
              </tr>
            ))}
        </tbody>
      </table>
      {!loading && rows && rows.length === 0 && (
        <div className="px-3">
          <EmptyState {...empty} />
        </div>
      )}
    </div>
  );
}
