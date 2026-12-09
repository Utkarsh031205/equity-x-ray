"use client";

import { RefreshCw, Search, X } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { RedFlagList } from "@/components/RedFlags";
import {
  Badge, Card, ConfirmButton, Disclaimer, ErrorBox, Loading, MethodBadge, PageHeader, Select, Tabs, cx, inputCls,
} from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { sevRank, titleCase } from "@/lib/format";
import type { RedFlag } from "@/lib/types";

type Method = {
  thresholds: { key: string; value: number; kind: string; rationale: string }[];
  governance_thresholds: { key: string; value: number; rationale: string }[];
  ratios: { code: string; label: string; unit: string; formula: string; group_label: string; not_applicable_for: string[] }[];
  analysis_version: string;
};

const SEVS = ["critical", "high", "moderate", "low", "informational"] as const;
const SEV_DOT: Record<string, string> = { critical: "bg-sev-critical", high: "bg-sev-high", moderate: "bg-sev-moderate", low: "bg-sev-low", informational: "bg-sev-info" };
const METHODS = ["financial", "statistical", "ml", "peer", "governance", "data_quality"];
const METHOD_LABEL: Record<string, string> = { financial: "Rule-based", statistical: "Statistical", ml: "Machine learning", peer: "Peer comparison", governance: "Governance", data_quality: "Data validation" };

function FlagsWorkspace() {
  const params = useSearchParams();
  const { data, error, loading, reload } = useApi<{ red_flags: RedFlag[] }>("/red-flags?latest_only=false&min_severity=informational");
  const [sevs, setSevs] = useState<Set<string>>(new Set(["critical", "high", "moderate"]));
  const [area, setArea] = useState("");
  const [method, setMethod] = useState("");
  const [period, setPeriod] = useState("latest");
  const [company, setCompany] = useState(params.get("company") ?? "");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState("severity");

  const all = useMemo(() => data?.red_flags ?? [], [data]);
  const latestByCompany = useMemo(() => {
    const m: Record<number, number> = {};
    all.forEach((f) => { if (f.category !== "governance" && f.fiscal_year) m[f.company_id] = Math.max(m[f.company_id] ?? 0, f.fiscal_year); });
    return m;
  }, [all]);
  const years = useMemo(() => Array.from(new Set(all.map((f) => f.fiscal_year).filter(Boolean) as number[])).sort((a, b) => b - a), [all]);
  const areas = useMemo(() => Array.from(new Set(all.map((f) => f.risk_area).filter(Boolean) as string[])).sort(), [all]);
  const companies = useMemo(() => Array.from(new Map(all.map((f) => [f.company_id, f.company_name ?? String(f.company_id)])).entries())
    .sort((a, b) => a[1].localeCompare(b[1])), [all]);

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const out = all.filter((f) =>
      sevs.has(f.severity) && (!area || f.risk_area === area) && (!method || f.category === method) &&
      (!company || String(f.company_id) === company) &&
      (period === "all" || (period === "latest" ? (f.category === "governance" || f.fiscal_year === latestByCompany[f.company_id]) : String(f.fiscal_year) === period)) &&
      (!needle || `${f.title} ${f.company_name} ${f.company_symbol} ${f.metric} ${f.risk_area}`.toLowerCase().includes(needle)));
    const key: Record<string, (a: RedFlag, b: RedFlag) => number> = {
      severity: (a, b) => sevRank(b.severity) - sevRank(a.severity) || (b.fiscal_year ?? 0) - (a.fiscal_year ?? 0),
      period: (a, b) => (b.fiscal_year ?? 0) - (a.fiscal_year ?? 0) || sevRank(b.severity) - sevRank(a.severity),
      company: (a, b) => (a.company_name ?? "").localeCompare(b.company_name ?? "") || sevRank(b.severity) - sevRank(a.severity),
      area: (a, b) => (a.risk_area ?? "").localeCompare(b.risk_area ?? "") || sevRank(b.severity) - sevRank(a.severity),
    };
    return [...out].sort(key[sort]);
  }, [all, sevs, area, method, company, period, q, sort, latestByCompany]);

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    rows.forEach((f) => (c[f.severity] = (c[f.severity] ?? 0) + 1));
    return c;
  }, [rows]);
  const byMethod = useMemo(() => {
    const c: Record<string, number> = {};
    rows.forEach((f) => (c[f.category] = (c[f.category] ?? 0) + 1));
    return c;
  }, [rows]);
  const toggleSev = (s: string) => setSevs((cur) => { const n = new Set(cur); if (n.has(s)) n.delete(s); else n.add(s); return n; });
  const active = area || method || company || q || period !== "latest";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {SEVS.map((s) => (
          <button key={s} onClick={() => toggleSev(s)} aria-pressed={sevs.has(s)}
            className={cx("inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[12.5px] transition-colors",
              sevs.has(s) ? "border-line bg-elevated text-ink" : "border-line-soft text-ink-3 hover:text-ink-2")}>
            <span className={cx("h-2 w-2 rounded-full", SEV_DOT[s], !sevs.has(s) && "opacity-40")} />
            {s === "informational" ? "Info" : titleCase(s)}
            <span className="num text-ink-3">{all.filter((f) => f.severity === s).length}</span>
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-[260px]">
          <Search size={14} className="pointer-events-none absolute left-3 top-[10px] text-ink-3" />
          <input aria-label="Search findings" className={inputCls + " pl-8"} placeholder="Search finding, company, metric…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <Select label="Risk area" value={area} onChange={setArea} options={[{ value: "", label: "All risk areas" }, ...areas.map((a) => ({ value: a, label: a }))]} />
        <Select label="Detection method" value={method} onChange={setMethod} options={[{ value: "", label: "All methods" }, ...METHODS.map((m) => ({ value: m, label: METHOD_LABEL[m] }))]} />
        <Select label="Financial period" value={period} onChange={setPeriod} options={[{ value: "latest", label: "Latest period" }, { value: "all", label: "All periods" }, ...years.map((y) => ({ value: String(y), label: `FY${y}` }))]} />
        <Select label="Company" value={company} onChange={setCompany} options={[{ value: "", label: "All companies" }, ...companies.map(([id, n]) => ({ value: String(id), label: n }))]} />
        <Select label="Sort" value={sort} onChange={setSort} options={[{ value: "severity", label: "Sort: severity" }, { value: "period", label: "Sort: period" }, { value: "company", label: "Sort: company" }, { value: "area", label: "Sort: risk area" }]} />
        {active && <button onClick={() => { setArea(""); setMethod(""); setCompany(""); setQ(""); setPeriod("latest"); }}
          className="inline-flex items-center gap-1 text-[12.5px] text-ink-3 hover:text-ink"><X size={13} />Clear</button>}
      </div>

      <ErrorBox error={error} />
      {loading ? <Loading rows={8} /> : (
        <Card pad={false} title={<span className="num">{rows.length} findings</span>}
          subtitle={<span className="flex flex-wrap gap-x-3">{SEVS.filter((s) => counts[s]).map((s) => <span key={s}>{counts[s]} {s === "informational" ? "info" : s}</span>)}</span>}
          actions={<div className="hidden flex-wrap gap-1.5 lg:flex">{Object.entries(byMethod).map(([m, n]) => <span key={m} className="inline-flex items-center gap-1"><MethodBadge method={m} /><span className="num text-[12px] text-ink-3">{n}</span></span>)}</div>}>
          <RedFlagList flags={rows.slice(0, 200)} showCompany empty="No findings match these filters." />
          {rows.length > 200 && <div className="border-t border-line-soft px-4 py-3 text-[12.5px] text-ink-3">Showing the first 200 of {rows.length}. Narrow the filters to see more.</div>}
        </Card>
      )}
      <div className="flex justify-end">
        <ConfirmButton size="sm" variant="ghost" title="Recompute all red flags?" confirmLabel="Recompute"
          body="Re-runs every rule, statistical test, Isolation Forest and peer comparison across all companies. This makes no Gemini calls."
          onConfirm={async () => { await api("/red-flags/recompute", { method: "POST" }); await reload(); }}>
          <RefreshCw size={13} />Recompute detection
        </ConfirmButton>
      </div>
      <Disclaimer />
    </div>
  );
}

function MethodologyTab() {
  const { data } = useApi<Method>("/methodology");
  if (!data) return <Loading rows={8} />;
  return (
    <div className="grid gap-6 xl:grid-cols-[1.3fr_1fr]">
      <Card title="Detection thresholds" subtitle={`Every threshold has a documented rationale · engine ${data.analysis_version}`} pad={false}>
        <table className="dt">
          <thead><tr><th>Threshold</th><th className="r">Value</th><th>Basis</th><th>Rationale</th></tr></thead>
          <tbody>{[...data.thresholds, ...data.governance_thresholds.map((g) => ({ ...g, kind: "governance" }))].map((t) => (
            <tr key={t.key}><td className="num text-[12px] text-ink-2">{t.key}</td><td className="r num">{t.value}</td>
              <td><Badge tone={t.kind === "literature" || t.kind === "regulatory" ? "accent" : t.kind === "statistical" ? "good" : "neutral"}>{titleCase(t.kind)}</Badge></td>
              <td className="text-[12.5px] text-ink-2">{t.rationale}</td></tr>))}
          </tbody>
        </table>
      </Card>
      <Card title="Ratio formulas" pad={false}>
        <table className="dt">
          <thead><tr><th>Ratio</th><th>Formula</th></tr></thead>
          <tbody>{data.ratios.map((r) => (
            <tr key={r.code}><td className="text-ink">{r.label}<div className="text-[12px] text-ink-3">{r.group_label} · {r.unit}</div></td>
              <td className="num text-[12px] text-ink-2">{r.formula}</td></tr>))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

export default function RedFlagsPage() {
  const [tab, setTab] = useState<"flags" | "method">("flags");
  return (
    <>
      <PageHeader title="Red flags" subtitle="Forensic indicators from accounting rules, statistical tests, machine learning and peer comparison — indicators to investigate, never conclusions." />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "flags", label: "Findings" }, { id: "method", label: "Methodology & thresholds" }]} />
      {tab === "flags" ? <Suspense fallback={<Loading rows={8} />}><FlagsWorkspace /></Suspense> : <MethodologyTab />}
    </>
  );
}
