"use client";

import {
  type ColumnDef,
  type SortingState,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ChevronsUpDown } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useState } from "react";
import { cn } from "@/lib/cn";
import { count } from "@/lib/format";
import { Button } from "./ui/controls";

declare module "@tanstack/react-table" {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars -- the names must match
  interface ColumnMeta<TData, TValue> {
    /** Right-aligned with digits of equal width. */
    number?: boolean;
    className?: string;
  }
}

// A table mixes value types, which TypeScript can only express with `any` here.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Columns<T> = ColumnDef<T, any>[];

interface Props<T> {
  /** Read out by screen readers. */
  label: string;
  rows: T[];
  columns: Columns<T>;
  rowKey: (row: T) => string;
  empty: ReactNode;
  /** Turn off for pages of a longer list: sorting one page would mislead. */
  sortable?: boolean;
  initialSort?: SortingState;
}

export function DataTable<T>({
  label,
  rows,
  columns,
  rowKey,
  empty,
  sortable = false,
  initialSort = [],
}: Props<T>) {
  const [sorting, setSorting] = useState<SortingState>(initialSort);
  // eslint-disable-next-line react-hooks/incompatible-library -- known for TanStack Table
  const table = useReactTable({
    data: rows,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getRowId: rowKey,
    enableSorting: sortable,
  });
  if (!rows.length) return <>{empty}</>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">{label}</caption>
        <thead>
          {table.getHeaderGroups().map((group) => (
            <tr key={group.id} className="border-b">
              {group.headers.map((header) => {
                const { column } = header;
                const sorted = column.getIsSorted();
                const Icon =
                  sorted === "asc" ? ArrowUp : sorted === "desc" ? ArrowDown : ChevronsUpDown;
                const title = flexRender(column.columnDef.header, header.getContext());
                return (
                  <th
                    key={header.id}
                    scope="col"
                    aria-sort={
                      sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : undefined
                    }
                    className={cn(
                      "px-4 py-2 text-left text-xs font-medium whitespace-nowrap text-soft",
                      column.columnDef.meta?.number && "text-right",
                    )}
                  >
                    {column.getCanSort() ? (
                      <button
                        type="button"
                        onClick={column.getToggleSortingHandler()}
                        className="inline-flex items-center gap-1 hover:text-ink"
                      >
                        {title}
                        <Icon className="size-3" aria-hidden />
                      </button>
                    ) : (
                      title
                    )}
                  </th>
                );
              })}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <tr key={row.id} className="border-b last:border-0 hover:bg-sunken/60">
              {row.getVisibleCells().map((cell) => (
                <td
                  key={cell.id}
                  className={cn(
                    "px-4 py-2 align-middle",
                    cell.column.columnDef.meta?.number &&
                      "text-right whitespace-nowrap tabular-nums",
                    cell.column.columnDef.meta?.className,
                  )}
                >
                  {flexRender(cell.column.columnDef.cell, cell.getContext())}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function CellLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="font-medium text-ink underline-offset-2 hover:underline">
      {children}
    </Link>
  );
}

export function Pager({
  offset,
  limit,
  total,
  onChange,
}: {
  offset: number;
  limit: number;
  total: number;
  onChange: (offset: number) => void;
}) {
  if (total <= limit && offset === 0) return null;
  return (
    <nav aria-label="Pages" className="flex items-center justify-between border-t px-4 py-2">
      <span className="text-xs text-soft">
        {count(offset + 1)}–{count(Math.min(offset + limit, total))} of {count(total)}
      </span>
      <div className="flex gap-1">
        <Button
          size="icon"
          aria-label="Previous page"
          disabled={offset === 0}
          onClick={() => onChange(Math.max(0, offset - limit))}
        >
          <ChevronLeft />
        </Button>
        <Button
          size="icon"
          aria-label="Next page"
          disabled={offset + limit >= total}
          onClick={() => onChange(offset + limit)}
        >
          <ChevronRight />
        </Button>
      </div>
    </nav>
  );
}
