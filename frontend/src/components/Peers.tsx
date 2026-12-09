"use client";

import { useState } from "react";
import { fmtUnit, titleCase } from "@/lib/format";
import { PeerBars, TrendChart } from "./charts";
import { Card, Notice, SampleBadge, SeverityBadge, cx } from "./ui";

export type Benchmark = {
  fiscal_year: number | null; consolidation: string; warnings: string[];
  companies: { id: number; name: string; symbol: string; is_sample: boolean; industry_group: string; latest_fiscal_year: number | null }[];
  table: { metric: string; label: string; unit: string; formula: string; direction: string; median: number | null;
    values: Record<string, { value: number | null; status: string; note: string | null; percentile: number | null }> }[];
  series: Record<string, Record<string, Record<string, number | null>>>;
  peer_flags: { id: number; title: string; severity: string; metric: string; methodology: string; fiscal_year: number }[];
};

function pctTone(p: number | null) {
  if (p === null) return "text-ink-3";
  if (p >= 67) return "text-good";
  if (p <= 33) return "text-high";
  return "text-ink-2";
}

export function BenchmarkView({ data, focusId }: { data: Benchmark; focusId?: number }) {
  const [metric, setMetric] = useState(data.table[0]?.metric ?? "");
  const row = data.table.find((t) => t.metric === metric) ?? data.table[0];
  if (!row) return <Notice tone="warn">No comparable ratios available.</Notice>;
  const bars = data.companies.map((c) => {
    const v = row.values[String(c.id)];
    return { name: c.name, value: v && (v.status === "valid" || v.status === "approximate") ? v.value : null, focus: c.id === focusId };
  });
  const s = data.series[metric] ?? {};
  const years = Array.from(new Set(Object.values(s).flatMap((x) => Object.keys(x)))).sort().slice(-6);
  const shownCompanies = data.companies.slice(0, 4); // fixed slot order; at most 4 series per line chart
  const trend = years.map((y) => Object.fromEntries([["fy", y], ...shownCompanies.map((c) => [String(c.id), s[String(c.id)]?.[y] ?? null])]));
  return (
    <div className="space-y-3">
      {data.warnings.map((w) => <Notice key={w} tone="warn">{w}</Notice>)}
      <Card pad={false} title={`Comparison on FY${data.fiscal_year ?? "—"} · ${data.consolidation}`}
        subtitle="Percentile = share of the other companies this one beats in the metric's favourable direction. Click a row to chart it.">
        <div className="overflow-x-auto">
          <table className="dt">
            <thead><tr><th>Metric</th>{data.companies.map((c) => (
              <th key={c.id} className={cx("r", c.id === focusId && "text-ink")}>{c.symbol ?? c.name}</th>))}<th className="r">Median</th></tr></thead>
            <tbody>
              {data.table.map((t) => (
                <tr key={t.metric} onClick={() => setMetric(t.metric)} className={cx("cursor-pointer", metric === t.metric && "[&>td]:bg-accent/[0.07]")}>
                  <td className="whitespace-nowrap text-ink-2" title={t.formula}>{t.label} <span className="text-ink-3">{t.direction === "higher_better" ? "↑" : "↓"}</span></td>
                  {data.companies.map((c) => {
                    const v = t.values[String(c.id)];
                    const ok = v && (v.status === "valid" || v.status === "approximate");
                    return <td key={c.id} className={cx("r num", c.id === focusId && "font-semibold")} title={v?.note ?? v?.status}>
                      {ok ? fmtUnit(v.value, t.unit) : <span className="text-ink-3">n/m</span>}
                      {ok && v.percentile !== null && <span className={cx("ml-1.5 text-[10.5px]", pctTone(v.percentile))}>p{v.percentile}</span>}
                    </td>;
                  })}
                  <td className="r num text-ink-2">{fmtUnit(t.median, t.unit)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <div className="grid gap-3 lg:grid-cols-2">
        <Card title={`${row.label} — FY${data.fiscal_year}`} subtitle={<span className="num">{row.formula}</span>}>
          <PeerBars rows={bars} unit={row.unit} median={row.median} />
        </Card>
        <Card title={`${row.label} — trend`} subtitle={data.companies.length > 4 ? "First four companies shown" : undefined}>
          <TrendChart data={trend} xKey="fy" unit={row.unit} height={200}
            series={shownCompanies.map((c) => ({ key: String(c.id), label: c.symbol ?? c.name }))} />
        </Card>
      </div>
      {data.peer_flags.length > 0 && (
        <Card title="Peer-group anomalies">
          {data.peer_flags.map((f) => (
            <div key={f.id} className="flex gap-3 border-b border-line py-2 last:border-0">
              <SeverityBadge severity={f.severity} />
              <div><div className="text-ink">{f.title}</div><div className="text-[12px] text-ink-3">{f.methodology}</div></div>
            </div>
          ))}
        </Card>
      )}
      <div className="flex flex-wrap gap-2 text-[11.5px] text-ink-3">
        {data.companies.map((c) => <span key={c.id} className="flex items-center gap-1">{c.name} · {titleCase(c.industry_group)} · latest FY{c.latest_fiscal_year} <SampleBadge show={c.is_sample} /></span>)}
      </div>
    </div>
  );
}
