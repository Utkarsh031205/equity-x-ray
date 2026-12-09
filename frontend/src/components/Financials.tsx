"use client";

import { useMemo, useState } from "react";
import { useApi } from "@/lib/api";
import { fmtNum, fmtUnit, titleCase } from "@/lib/format";
import type { RatioSeries } from "@/lib/types";
import { TrendChart } from "./charts";
import { Badge, Card, ErrorBox, Loading, Notice, Select, cx, Segmented } from "./ui";

type Statements = {
  years: number[]; consolidation: string; unit: string;
  statements: Record<string, { code: string; label: string; unit: string; values: Record<string, number | null> }[]>;
  provenance: Record<string, Record<string, { statement_id: number; source: string; source_type: string;
    source_reference: string | null; validation_status: string; validation_notes: { message: string; level: string }[] | null;
    is_sample: boolean; extracted_at: string }>>;
};

const ST_LABEL: Record<string, string> = { income: "Income statement", balance: "Balance sheet", cashflow: "Cash flow statement", notes: "Notes & disclosures" };

export function ConsolidationToggle({ value, onChange, options }: { value: string; onChange: (v: string) => void; options?: string[] }) {
  const opts = options?.length ? options : ["consolidated", "standalone"];
  return <Select value={value} onChange={onChange} options={opts.map((o) => ({ value: o, label: titleCase(o) }))} />;
}

export function StatementsPanel({ companyId, consolidation }: { companyId: number; consolidation: string }) {
  const { data, error, loading } = useApi<Statements>(`/companies/${companyId}/statements?consolidation=${consolidation}`);
  const [which, setWhich] = useState("income");
  if (loading) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  if (!data || !data.years.length) return <Notice tone="warn">No {consolidation} statements available for this company.</Notice>;
  const years = data.years.slice(-8);
  const latest = data.provenance[`FY${years[years.length - 1]}`] ?? {};
  const issues = Object.entries(data.provenance).flatMap(([fy, st]) =>
    Object.values(st).flatMap((p) => (p.validation_notes ?? []).map((n) => `${fy}: ${n.message}`)));
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Statement" value={which} onChange={setWhich} options={Object.keys(data.statements).map((k) => ({ value: k, label: ST_LABEL[k] ?? k }))} />
        <span className="ml-auto text-[11.5px] text-ink-3">INR crore · {data.consolidation} · missing values shown as “—” (never zero-filled)</span>
      </div>
      <Card pad={false}>
        <div className="overflow-x-auto">
          <table className="dt">
            <thead><tr><th>Line item</th>{years.map((y) => <th key={y} className="r">FY{y}</th>)}</tr></thead>
            <tbody>
              {(data.statements[which] ?? []).map((row) => (
                <tr key={row.code}>
                  <td className="text-ink-2">{row.label}{row.unit !== "INR crore" && <span className="text-ink-3"> ({row.unit})</span>}</td>
                  {years.map((y) => <td key={y} className="r num">{fmtNum(row.values[`FY${y}`], row.unit === "INR" ? 2 : 0)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <div className="grid gap-3 md:grid-cols-2">
        <Card title="Data provenance (latest period)">
          {Object.entries(latest).map(([st, p]) => (
            <div key={st} className="flex items-start justify-between gap-3 border-b border-line/70 py-1.5 text-[12px] last:border-0">
              <span className="text-ink-3">{ST_LABEL[st] ?? st} #{p.statement_id}</span>
              <span className="text-right text-ink-2">{p.source} <span className="text-ink-3">({p.source_type})</span>
                <span className="block text-[11px] text-ink-3">{p.source_reference}</span>
                <Badge tone={p.validation_status === "valid" ? "good" : p.validation_status === "failed" ? "bad" : "warn"}>{p.validation_status}</Badge>
              </span>
            </div>
          ))}
        </Card>
        <Card title="Accounting validation">
          {issues.length ? <ul className="list-disc space-y-0.5 pl-4 text-[12px] text-ink-2">{issues.slice(0, 12).map((i) => <li key={i}>{i}</li>)}</ul>
            : <div className="text-[12px] text-ink-2">All periods pass balance-sheet identity, PBT and tax reconciliation and sign checks.</div>}
        </Card>
      </div>
    </div>
  );
}

const STATUS_TONE: Record<string, "good" | "warn" | "bad" | "neutral"> = {
  valid: "good", approximate: "warn", insufficient_data: "neutral", division_by_zero: "neutral", not_meaningful: "neutral", not_applicable: "neutral",
};

export function RatioPanel({ companyId, consolidation }: { companyId: number; consolidation: string }) {
  const { data, error, loading } = useApi<{ ratios: RatioSeries[]; analysis_version: string }>(`/companies/${companyId}/ratios?consolidation=${consolidation}`);
  const [sel, setSel] = useState<string>("roce");
  const [group, setGroup] = useState("all");
  const groups = useMemo(() => Array.from(new Set((data?.ratios ?? []).map((r) => r.group ?? "other"))), [data]);
  if (loading) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  if (!data?.ratios.length) return <Notice tone="warn">No ratios computed for this basis.</Notice>;
  const years = Array.from(new Set(data.ratios.flatMap((r) => r.series.map((s) => s.fiscal_year)))).sort().slice(-7);
  const shown = data.ratios.filter((r) => group === "all" || r.group === group);
  const cur = data.ratios.find((r) => r.code === sel) ?? data.ratios[0];
  const chartData = cur.series.map((s) => ({ fy: `FY${s.fiscal_year}`, v: s.status === "valid" || s.status === "approximate" ? s.value : null }));
  const latest = cur.series[cur.series.length - 1];
  return (
    <div className="grid gap-3 xl:grid-cols-[1.25fr_1fr]">
      <Card pad={false} title="Deterministic ratios" actions={
        <Select value={group} onChange={setGroup} options={[{ value: "all", label: "All groups" }, ...groups.map((g) => ({ value: g, label: titleCase(g) }))]} />}>
        <div className="max-h-[560px] overflow-auto">
          <table className="dt">
            <thead><tr><th>Ratio</th>{years.map((y) => <th key={y} className="r">FY{y}</th>)}</tr></thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.code} onClick={() => setSel(r.code)} className={cx("cursor-pointer", sel === r.code && "[&>td]:bg-accent/[0.07]")}>
                  <td className="whitespace-nowrap text-ink-2">{r.label} <span className="text-ink-3">{r.unit}</span></td>
                  {years.map((y) => {
                    const s = r.series.find((x) => x.fiscal_year === y);
                    const ok = s && (s.status === "valid" || s.status === "approximate");
                    return <td key={y} className={cx("r num", s?.status === "approximate" && "text-moderate")}
                      title={s ? `${s.status}${s.note ? ": " + s.note : ""}` : "not computed"}>
                      {ok ? fmtUnit(s!.value, r.unit) : <span className="text-ink-3">{s ? "n/m" : "—"}</span>}
                    </td>;
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="border-t border-line px-3.5 py-2 text-[11px] text-ink-3">
          <span className="text-moderate">Amber</span> = approximation (e.g. closing instead of average balance). “n/m” = insufficient data, zero denominator, not meaningful or not applicable — hover for the reason. Engine {data.analysis_version}.
        </div>
      </Card>
      <Card title={cur.label} subtitle={<span className="num">{cur.formula}</span>}>
        <TrendChart data={chartData} xKey="fy" series={[{ key: "v", label: cur.label }]} unit={cur.unit} height={190} zeroLine />
        <h4 className="mb-1.5 mt-4 flex items-center gap-2 text-[12px] text-ink-3">
          Inputs · FY{latest.fiscal_year} <Badge tone={STATUS_TONE[latest.status] ?? "neutral"}>{latest.status}</Badge>
        </h4>
        {latest.note && <p className="mb-2 text-[12px] text-ink-2">{latest.note}</p>}
        <table className="dt text-[12px]">
          <thead><tr><th>Input</th><th className="r">Value</th><th>Source</th></tr></thead>
          <tbody>
            {Object.entries(latest.inputs).map(([k, inp]) => (
              <tr key={k}>
                <td className="text-ink-2">{String(inp.label ?? k)} <span className="num text-ink-3">FY{String(inp.fiscal_year)}</span></td>
                <td className="r num">{fmtUnit(inp.value as number, String(inp.unit ?? ""))}</td>
                <td className="text-[11px] text-ink-3">{inp.derived ? <span className="num">derived: {String(inp.formula)}</span> : String(inp.source ?? "")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
