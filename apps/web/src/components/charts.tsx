"use client";

import { type ReactNode, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  type TooltipContentProps,
  XAxis,
  YAxis,
} from "recharts";
import { bucketLabel } from "@/lib/ranges";
import { Button } from "./ui/controls";
import { Empty, Panel } from "./ui/display";

export interface Series {
  key: string;
  label: string;
  /** A CSS color. It belongs to the series, not to its position. */
  color: string;
}

/** Hues in the order that was checked for color blindness. The rest share a gray. */
export const HUES = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => `var(--series-${n})`);
export const OTHER = "var(--line-strong)";

export type Point = { bucket: string } & Record<string, number | string | null>;

const axis = {
  tick: { fill: "var(--ink-soft)", fontSize: 11 },
  tickLine: false,
  axisLine: { stroke: "var(--line-strong)" },
} as const;
const grid = <CartesianGrid vertical={false} stroke="var(--line)" />;

function Key({ color, line }: { color: string; line: boolean }) {
  return (
    <span
      aria-hidden
      className={line ? "h-0.5 w-3 rounded-full" : "size-2.5 rounded-[2px]"}
      style={{ background: color }}
    />
  );
}

function Readout({
  active,
  payload,
  label,
  series,
  format,
  bucket,
}: Partial<TooltipContentProps> & {
  series: Series[];
  format: (value: number | null) => string;
  bucket: string;
}) {
  if (!active || !payload?.length) return null;
  const point = payload[0]?.payload as Point;
  return (
    <div className="rounded-md border bg-surface px-3 py-2 text-xs shadow-md">
      <p className="mb-1 text-soft">
        {bucket === "hour"
          ? new Date(String(label)).toLocaleString()
          : bucketLabel(String(label), bucket)}
      </p>
      {series.map((s) => (
        <p key={s.key} className="flex items-center gap-2">
          <Key color={s.color} line />
          <span className="font-semibold tabular-nums">
            {format(point[s.key] as number | null)}
          </span>
          <span className="text-soft">{s.label}</span>
        </p>
      ))}
    </div>
  );
}

interface TimeChartProps {
  title: string;
  points: Point[];
  series: Series[];
  bucket: string;
  format: (value: number | null) => string;
  /** For the axis, when its labels need another precision. */
  tick?: (value: number) => string;
  kind?: "line" | "stacked";
  empty?: ReactNode;
}

/** A chart over time in a panel, with the same data as a table one click away. */
export function TimeChart({
  title,
  points,
  series,
  bucket,
  format,
  tick = format,
  kind = "line",
  empty = "Nothing was recorded in this period.",
}: TimeChartProps) {
  const [asTable, setAsTable] = useState(false);
  const hasData = points.some((p) => series.some((s) => p[s.key]));
  const shared = { data: points, margin: { top: 8, right: 8, bottom: 0, left: 0 } };
  const axes = [
    <XAxis
      key="x"
      dataKey="bucket"
      tickFormatter={(v: string) => bucketLabel(v, bucket)}
      minTickGap={32}
      {...axis}
    />,
    <YAxis
      key="y"
      width={58}
      tickFormatter={(v: number) => tick(v)}
      {...axis}
      axisLine={false}
      allowDecimals
    />,
    <Tooltip
      key="tip"
      isAnimationActive={false}
      cursor={kind === "line" ? { stroke: "var(--line-strong)" } : { fill: "var(--sunken)" }}
      content={(props) => <Readout {...props} series={series} format={format} bucket={bucket} />}
    />,
  ];
  return (
    <Panel
      title={title}
      action={
        hasData && (
          <Button
            tone="ghost"
            size="small"
            aria-pressed={asTable}
            onClick={() => setAsTable(!asTable)}
          >
            {asTable ? "Show chart" : "Show table"}
          </Button>
        )
      }
    >
      {!hasData ? (
        <Empty title="No data">{empty}</Empty>
      ) : asTable ? (
        <DataView points={points} series={series} bucket={bucket} format={format} />
      ) : (
        <figure aria-label={title}>
          {series.length > 1 && (
            <figcaption className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-soft">
              {series.map((s) => (
                <span key={s.key} className="inline-flex items-center gap-1.5">
                  <Key color={s.color} line={kind === "line"} />
                  {s.label}
                </span>
              ))}
            </figcaption>
          )}
          <ResponsiveContainer width="100%" height={220}>
            {kind === "line" ? (
              <LineChart {...shared}>
                {grid}
                {axes}
                {series.map((s) => (
                  <Line
                    key={s.key}
                    dataKey={s.key}
                    name={s.label}
                    stroke={s.color}
                    strokeWidth={2}
                    // A lone point between gaps would otherwise be invisible.
                    dot={points.filter((p) => p[s.key] !== null).length < 8 ? { r: 3 } : false}
                    activeDot={{ r: 4, stroke: "var(--surface)", strokeWidth: 2 }}
                    isAnimationActive={false}
                  />
                ))}
              </LineChart>
            ) : (
              <BarChart {...shared}>
                {grid}
                {axes}
                {series.map((s) => (
                  <Bar
                    key={s.key}
                    dataKey={s.key}
                    name={s.label}
                    stackId="all"
                    fill={s.color}
                    stroke="var(--surface)"
                    strokeWidth={1}
                    maxBarSize={24}
                    isAnimationActive={false}
                  />
                ))}
              </BarChart>
            )}
          </ResponsiveContainer>
        </figure>
      )}
    </Panel>
  );
}

function DataView({ points, series, bucket, format }: Omit<TimeChartProps, "title" | "kind">) {
  return (
    <div className="max-h-60 overflow-auto" tabIndex={0}>
      <table className="w-full text-xs">
        <thead className="sticky top-0 bg-surface text-soft">
          <tr>
            <th scope="col" className="py-1 text-left font-medium">
              {bucket === "hour" ? "Hour" : "Day (UTC)"}
            </th>
            {series.map((s) => (
              <th key={s.key} scope="col" className="py-1 text-right font-medium">
                {s.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {points.map((p) => (
            <tr key={p.bucket} className="border-t">
              <th scope="row" className="py-1 text-left font-normal">
                {bucket === "hour"
                  ? new Date(p.bucket).toLocaleString()
                  : bucketLabel(p.bucket, bucket)}
              </th>
              {series.map((s) => (
                <td key={s.key} className="py-1 text-right">
                  {format(p[s.key] as number | null)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Named bars on one baseline. The values stand beside them, so no table view is needed. */
export function RankedBars({
  rows,
  format,
  max,
  color = "var(--series-1)",
}: {
  rows: { label: string; value: number | null; note?: string }[];
  format: (value: number | null) => string;
  max?: number;
  color?: string;
}) {
  const top = max ?? Math.max(...rows.map((r) => r.value ?? 0), 0);
  return (
    <ul className="space-y-2.5">
      {rows.map((row) => (
        <li key={row.label}>
          <div className="mb-1 flex items-baseline justify-between gap-3 text-sm">
            <span className="min-w-0 truncate" title={row.label}>
              {row.label}
            </span>
            <span className="shrink-0 tabular-nums">
              {row.note && <span className="mr-2 text-xs text-soft">{row.note}</span>}
              <span className="font-medium">{format(row.value)}</span>
            </span>
          </div>
          <div className="h-2 rounded-r bg-sunken" aria-hidden>
            <div
              className="h-2 rounded-r"
              style={{
                width: `${top > 0 ? ((row.value ?? 0) / top) * 100 : 0}%`,
                background: color,
              }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

export interface Tradeoff {
  name: string;
  cost: number;
  quality: number;
  color: string;
}

export function CostQualityChart({
  points,
  formatCost,
}: {
  points: Tradeoff[];
  formatCost: (value: number) => string;
}) {
  const highest = Math.max(...points.map((p) => p.cost));
  const best = Math.max(...points.map((p) => p.quality));
  const upper = points.find((p) => p.quality === best);
  return (
    <figure aria-label={points.map((p) => `${p.name}: ${p.quality}% at ${p.cost} USD`).join("; ")}>
      <ResponsiveContainer width="100%" height={220}>
        <ScatterChart margin={{ top: 24, right: 24, bottom: 4, left: 0 }}>
          <CartesianGrid stroke="var(--line)" />
          <XAxis
            type="number"
            dataKey="cost"
            domain={[0, highest > 0 ? highest * 1.25 : 1]}
            tickFormatter={formatCost}
            {...axis}
          />
          <YAxis type="number" dataKey="quality" domain={[0, 100]} unit="%" width={48} {...axis} />
          {points.map((p) => (
            <Scatter
              key={p.name}
              data={[p]}
              fill={p.color}
              stroke="var(--surface)"
              strokeWidth={2}
              isAnimationActive={false}
            >
              <LabelList
                dataKey="name"
                // Away from each other, because close points are common.
                position={p === upper ? "top" : "bottom"}
                fill="var(--ink)"
                fontSize={12}
              />
            </Scatter>
          ))}
        </ScatterChart>
      </ResponsiveContainer>
      <figcaption className="text-center text-xs text-soft">
        Mean estimated cost per case against pass rate
      </figcaption>
    </figure>
  );
}
