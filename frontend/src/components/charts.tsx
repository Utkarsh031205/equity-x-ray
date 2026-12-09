"use client";

/* Charts follow the validated dark categorical slots (fixed order, never cycled), one y-axis per chart,
   2px lines, recessive grid, crosshair tooltip, legend for >=2 series plus direct end-labels. */
import {
  Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { fmtNum, fmtUnit } from "@/lib/format";

export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)"];
const AXIS = { stroke: "var(--border)", tick: { fill: "var(--text-3)", fontSize: 11.5 }, tickLine: false };

export type SeriesDef = { key: string; label: string };

function TooltipBox({ active, payload, label, unit }: {
  active?: boolean; payload?: { color: string; name: string; value: number | null; dataKey: string }[]; label?: string; unit?: string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-line bg-elevated px-3 py-2 text-[12px] shadow-xl">
      <div className="mb-1 font-medium text-ink-2">{label}</div>
      {payload.map((p) => (
        <div key={p.dataKey} className="flex items-center justify-between gap-4">
          <span className="flex items-center gap-1.5 text-ink-2"><span className="h-2 w-2 rounded-sm" style={{ background: p.color }} />{p.name}</span>
          <span className="num text-ink">{p.value === null || p.value === undefined ? "n/a" : fmtUnit(p.value, unit)}</span>
        </div>
      ))}
    </div>
  );
}

export function Legend({ series }: { series: SeriesDef[] }) {
  if (series.length < 2) return null;
  return (
    <div className="mb-3 flex flex-wrap gap-4 text-[12px] text-ink-2">
      {series.map((s, i) => (
        <span key={s.key} className="flex items-center gap-1.5">
          <span className="h-[3px] w-3.5 rounded-full" style={{ background: SERIES[i] }} />{s.label}
        </span>
      ))}
    </div>
  );
}

const axisFmt = (unit?: string) => (v: number) =>
  unit === "%" ? `${fmtNum(v, 0)}%` : unit === "x" ? `${fmtNum(v, 1)}x` : Math.abs(v) >= 1000 ? `${fmtNum(v / 1000, 1)}k` : fmtNum(v, 0);

/** Multi-series line chart (all series must share one unit — one axis). */
export function TrendChart({ data, xKey, series, unit, height = 220, zeroLine }: {
  data: Record<string, unknown>[]; xKey: string; series: SeriesDef[]; unit?: string; height?: number; zeroLine?: boolean;
}) {
  const last = data[data.length - 1] ?? {};
  // Direct end-labels only where they won't collide (legend always present for >= 2 series).
  const vals = data.flatMap((r) => series.map((s) => r[s.key])).filter((v): v is number => typeof v === "number");
  const range = vals.length ? Math.max(...vals) - Math.min(...vals) || 1 : 1;
  const labelled = new Set<string>();
  const placed: number[] = [];
  for (const s of series) {
    const v = last[s.key];
    if (typeof v !== "number") continue;
    if (placed.every((p) => Math.abs(p - v) / range > 0.08)) { labelled.add(s.key); placed.push(v); }
  }
  return (
    <div>
      <Legend series={series} />
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 6, right: series.length > 1 ? 84 : 16, left: 0, bottom: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--border-soft)" strokeDasharray="0" />
            <XAxis dataKey={xKey} {...AXIS} />
            <YAxis {...AXIS} axisLine={false} width={48} tickFormatter={axisFmt(unit)} />
            {zeroLine && <ReferenceLine y={0} stroke="var(--border)" />}
            <Tooltip content={<TooltipBox unit={unit} />} cursor={{ stroke: "var(--text-3)", strokeDasharray: "3 3" }} />
            {series.map((s, i) => (
              <Line key={s.key} dataKey={s.key} name={s.label} stroke={SERIES[i]} strokeWidth={2} connectNulls={false}
                dot={false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--surface)" }} isAnimationActive={false}
                label={series.length > 1 ? ({ x, y, index }: { x?: number | string; y?: number | string; index?: number }) =>
                  index === data.length - 1 && labelled.has(s.key) ? (
                    <text x={Number(x ?? 0) + 6} y={Number(y ?? 0) + 3} fill="var(--text-2)" fontSize={11}>{s.label}</text>
                  ) : <g /> : undefined} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

/** Single-measure bars; negative values hang below a zero baseline. */
export function BarSeries({ data, xKey, yKey, label, unit, height = 200, highlight }: {
  data: Record<string, unknown>[]; xKey: string; yKey: string; label: string; unit?: string; height?: number;
  highlight?: (row: Record<string, unknown>) => boolean;
}) {
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 6, right: 12, left: 0, bottom: 0 }} barCategoryGap="28%">
          <CartesianGrid vertical={false} stroke="var(--border-soft)" />
          <XAxis dataKey={xKey} {...AXIS} />
          <YAxis {...AXIS} axisLine={false} width={48} tickFormatter={axisFmt(unit)} />
          <ReferenceLine y={0} stroke="var(--border)" />
          <Tooltip content={<TooltipBox unit={unit} />} cursor={{ fill: "rgba(255,255,255,0.04)" }} />
          <Bar dataKey={yKey} name={label} radius={[4, 4, 0, 0]} isAnimationActive={false}>
            {data.map((row, i) => (
              <Cell key={i} fill={highlight?.(row) ? "var(--series-2)" : "var(--series-1)"} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Horizontal comparison bars (peers) with the focus company highlighted and the peer median marked. */
export function PeerBars({ rows, unit, median, height }: {
  rows: { name: string; value: number | null; focus?: boolean }[]; unit?: string; median?: number | null; height?: number;
}) {
  const data = rows.map((r) => ({ ...r, value: r.value ?? 0, missing: r.value === null }));
  return (
    <div style={{ height: height ?? Math.max(90, rows.length * 30 + 20) }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 52, left: 4, bottom: 0 }} barCategoryGap="22%">
          <CartesianGrid horizontal={false} stroke="var(--border-soft)" />
          <XAxis type="number" {...AXIS} tickFormatter={axisFmt(unit)} />
          <YAxis type="category" dataKey="name" {...AXIS} axisLine={false} width={150}
            tickFormatter={(v: string) => (v.length > 22 ? v.slice(0, 21) + "…" : v)} />
          {median != null && <ReferenceLine x={median} stroke="var(--text-3)" strokeDasharray="4 3"
            label={{ value: "median", fill: "var(--text-3)", fontSize: 10, position: "top" }} />}
          <Tooltip content={<TooltipBox unit={unit} />} cursor={{ fill: "rgba(255,255,255,0.04)" }} />
          <Bar dataKey="value" name="Value" radius={[0, 4, 4, 0]} isAnimationActive={false}
            label={{ position: "right", fill: "var(--text-2)", fontSize: 10.5, formatter: (v: unknown) => fmtUnit(Number(v), unit) }}>
            {data.map((r, i) => <Cell key={i} fill={r.focus ? "var(--series-2)" : "var(--series-1)"} fillOpacity={r.missing ? 0.15 : 1} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function Sparkline({ values, height = 28 }: { values: (number | null)[]; height?: number }) {
  const data = values.map((v, i) => ({ i, v }));
  return (
    <div style={{ height, width: 84 }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 3, right: 3, left: 3, bottom: 3 }}>
          <Line dataKey="v" stroke="var(--series-1)" strokeWidth={1.5} dot={false} isAnimationActive={false} connectNulls={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
