"use client";

import { ChevronDown, ChevronRight, ExternalLink, FileText } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { fmtUnit, titleCase } from "@/lib/format";
import type { Interpretation, RedFlag } from "@/lib/types";
import { TrendChart } from "./charts";
import { BasisBadge, Empty, MethodBadge, SampleBadge, SectionLabel, SeverityBadge, Skeleton, cx } from "./ui";

/** First FY-keyed numeric series in a finding's historical comparison (what the trend chart plots). */
function primarySeries(h: Record<string, unknown> | null): { name: string; points: { fy: string; v: number | null }[] } | null {
  for (const [k, v] of Object.entries(h ?? {})) {
    if (!v || typeof v !== "object" || Array.isArray(v)) continue;
    const entries = Object.entries(v as Record<string, unknown>).filter(([fy]) => fy.startsWith("FY"));
    if (entries.length >= 2 && entries.some(([, x]) => typeof x === "number")) {
      return { name: k, points: entries.sort(([a], [b]) => a.localeCompare(b)).slice(-8)
        .map(([fy, x]) => ({ fy, v: typeof x === "number" ? x : null })) };
    }
  }
  return null;
}

function OtherSeries({ h, skip }: { h: Record<string, unknown>; skip?: string }) {
  const series = Object.entries(h).filter(([k, v]) => k !== skip && v && typeof v === "object" && !Array.isArray(v) &&
    Object.keys(v as object).some((x) => x.startsWith("FY")));
  if (!series.length) return null;
  const years = Array.from(new Set(series.flatMap(([, v]) => Object.keys(v as object)))).filter((y) => y.startsWith("FY")).sort().slice(-6);
  return (
    <div className="mt-3 overflow-x-auto rounded-lg border border-line-soft">
      <table className="dt text-[12px]">
        <thead><tr><th>Series</th>{years.map((y) => <th key={y} className="r">{y}</th>)}</tr></thead>
        <tbody>{series.map(([k, v]) => (
          <tr key={k}><td className="text-ink-2">{titleCase(k)}</td>
            {years.map((y) => {
              const val = (v as Record<string, number | null>)[y];
              return <td key={y} className="r num">{val === null || val === undefined ? "—" : Number(val).toLocaleString("en-IN", { maximumFractionDigits: 2 })}</td>;
            })}</tr>))}
        </tbody>
      </table>
    </div>
  );
}

function SourceRefs({ refs }: { refs: Record<string, unknown>[] }) {
  if (!refs?.length) return <div className="text-[12.5px] text-ink-3">No source reference recorded.</div>;
  const docs = refs.filter((r) => r.document_id);
  const disclosures = refs.filter((r) => r.source_reference && !r.document_id);
  const lineItems = refs.filter((r) => !r.source_reference && !r.document_id);
  return (
    <div className="space-y-1.5 text-[12.5px]">
      {docs.map((r, i) => (
        <Link key={`d${i}`} href={`/documents/${r.document_id}?page=${r.page ?? 1}`} className="flex items-center gap-1.5 text-accent hover:underline">
          <FileText size={12} />{String(r.source_reference ?? "Document")}{r.page ? ` · page ${r.page}` : ""}
        </Link>))}
      {disclosures.map((r, i) => <div key={`g${i}`} className="text-ink-2">{String(r.source_reference)}{r.page ? ` · p.${r.page}` : ""}</div>)}
      {lineItems.length > 0 && (
        <div className="text-ink-3">
          {lineItems.length} reported line item{lineItems.length > 1 ? "s" : ""} from financial statements
          {lineItems[0].source ? <span> — {String(lineItems[0].source).split(";")[0]}</span> : null}
        </div>
      )}
    </div>
  );
}

function Interpretations({ flagId }: { flagId: number }) {
  const { data, loading } = useApi<{ interpretations: Interpretation[] }>(`/red-flags/${flagId}`);
  if (loading) return <div className="space-y-2"><Skeleton className="h-4 w-3/4" /><Skeleton className="h-4 w-1/2" /></div>;
  const items = data?.interpretations ?? [];
  if (!items.length) return (
    <div className="text-[12.5px] text-ink-3">
      No AI interpretation yet. Start an investigation on this company to have the agents interpret this finding.
    </div>);
  return (
    <div className="space-y-2">
      {items.slice(0, 2).map((i, k) => (
        <div key={k} className="rounded-lg border border-dashed border-accent/30 px-3 py-2.5">
          <div className="mb-1 flex flex-wrap items-center gap-2 text-[12px]">
            <BasisBadge basis="interpretation" /><span className="text-ink-2">{titleCase(i.agent)}</span>
            <span className="text-ink-3">· {i.model}</span>
            <Link href={`/investigations/${i.investigation_id}`} className="ml-auto inline-flex items-center gap-1 text-accent hover:underline">
              Investigation <ExternalLink size={11} /></Link>
          </div>
          <div className="text-[13px] text-ink">{i.statement}</div>
        </div>))}
    </div>
  );
}

function Detail({ f }: { f: RedFlag }) {
  const series = primarySeries(f.historical_comparison);
  return (
    <div className="fade-in grid gap-x-8 gap-y-5 border-t border-line-soft bg-bg/40 px-5 pb-5 pt-4 lg:grid-cols-[1.1fr_1fr]">
      <div className="space-y-5">
        <div className="grid grid-cols-3 gap-3">
          <div><SectionLabel className="mb-1">Observed value</SectionLabel>
            <div className="num text-[16px] text-ink">{f.current_value !== null ? fmtUnit(f.current_value, f.unit) : "—"}</div>
            <div className="text-[12px] text-ink-3">{titleCase(f.metric)}</div></div>
          <div><SectionLabel className="mb-1">Period</SectionLabel>
            <div className="num text-[16px] text-ink">{f.fiscal_year ? `FY${f.fiscal_year}` : "—"}</div>
            <div className="text-[12px] text-ink-3">{f.consolidation ?? "disclosure"}</div></div>
          <div><SectionLabel className="mb-1">{f.baseline?.label ?? "Baseline"}</SectionLabel>
            <div className="num text-[16px] text-ink">{f.baseline ? fmtUnit(f.baseline.value, f.baseline.label.includes("percentile") ? "" : f.unit) : "See threshold"}</div>
            {f.baseline?.modified_z !== undefined && <div className="num text-[12px] text-ink-3">modified z {f.baseline.modified_z}</div>}</div>
        </div>
        <div><SectionLabel>Detection threshold</SectionLabel><p className="text-[13px] leading-relaxed text-ink-2">{f.methodology}</p></div>
        {series && (
          <div><SectionLabel>Historical trend · {titleCase(series.name)}</SectionLabel>
            <TrendChart data={series.points} xKey="fy" series={[{ key: "v", label: titleCase(series.name) }]} unit={f.unit ?? undefined} height={130} zeroLine />
          </div>)}
        {f.historical_comparison && <OtherSeries h={f.historical_comparison} skip={series?.name} />}
        <div><SectionLabel>Supporting evidence</SectionLabel>
          <ul className="space-y-1.5 text-[12.5px]">
            {f.evidence.map((e, i) => (
              <li key={i} className="flex flex-wrap items-baseline gap-x-2 text-ink-2">
                {e.label ? <>
                  <span className="text-ink">{String(e.label)}</span>
                  {e.fiscal_year ? <span className="num text-ink-3">FY{String(e.fiscal_year)}</span> : e.date ? <span className="num text-ink-3">{String(e.date)}</span> : null}
                  {e.value !== undefined && e.value !== null && <span className="num text-ink">{fmtUnit(Number(e.value), String(e.unit ?? ""))}</span>}
                  {e.formula && e.formula !== "feature" ? <span className="text-ink-3">= {String(e.formula)}</span> : null}
                  {e.status && e.status !== "valid" ? <span className="text-warning">({String(e.status)})</span> : null}
                  {e.description ? <div className="w-full text-ink-3">{String(e.description)}</div> : null}
                </> : <span className="num">{JSON.stringify(e)}</span>}
              </li>))}
          </ul>
        </div>
      </div>
      <div className="space-y-5">
        {f.why_it_matters && <div><SectionLabel>Why this matters · {f.risk_area}</SectionLabel><p className="text-[13px] leading-relaxed text-ink-2">{f.why_it_matters}</p></div>}
        <div><SectionLabel>Possible explanations</SectionLabel>
          <ul className="list-disc space-y-1 pl-4 text-[13px] text-ink-2">{f.potential_explanations.map((x) => <li key={x}>{x}</li>)}</ul></div>
        <div><SectionLabel>What to check next</SectionLabel>
          <ul className="list-disc space-y-1 pl-4 text-[13px] text-ink-2">{f.recommended_investigation.map((x) => <li key={x}>{x}</li>)}</ul></div>
        <div><SectionLabel>Source reference</SectionLabel><SourceRefs refs={f.source_reference} /></div>
        <div><SectionLabel>AI interpretation</SectionLabel><Interpretations flagId={f.id} /></div>
        <p className="text-[11.5px] leading-relaxed text-ink-3">{f.disclaimer}</p>
      </div>
    </div>
  );
}

export function RedFlagRow({ f, showCompany }: { f: RedFlag; showCompany?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-b border-line-soft last:border-0">
      <button onClick={() => setOpen(!open)} aria-expanded={open}
        className="grid w-full grid-cols-[18px_88px_1fr_auto] items-start gap-3 px-4 py-3 text-left transition-colors hover:bg-white/[0.015] @3xl:grid-cols-[18px_88px_1fr_150px_110px_70px]">
        {open ? <ChevronDown size={15} className="mt-0.5 text-ink-3" /> : <ChevronRight size={15} className="mt-0.5 text-ink-3" />}
        <div className="pt-px"><SeverityBadge severity={f.severity} /></div>
        <div className="min-w-0">
          <div className="text-[13.5px] text-ink">{f.title}</div>
          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-ink-3">
            {showCompany && (
              <Link onClick={(e) => e.stopPropagation()} href={`/companies/${f.company_id}?tab=flags`} className="font-medium text-ink-2 hover:text-accent">
                {f.company_name}</Link>)}
            {showCompany && f.company_symbol && <span className="num">{f.company_symbol}</span>}
            {f.risk_area && <span>{f.risk_area}</span>}
            <span className="@3xl:hidden">· {f.method ?? f.category}{f.fiscal_year ? ` · FY${f.fiscal_year}` : ""}</span>
            {showCompany && <SampleBadge show={f.is_sample} />}
          </div>
        </div>
        <div className="hidden @3xl:block"><MethodBadge method={f.category} /></div>
        <div className="text-right">
          {f.current_value !== null && f.metric ? <>
            <div className="num text-[13px] text-ink">{fmtUnit(f.current_value, f.unit)}</div>
            <div className="truncate text-[11.5px] text-ink-3">{titleCase(f.metric)}</div>
          </> : <span className="text-ink-3">—</span>}
        </div>
        <div className="num hidden text-right text-[12.5px] text-ink-2 @3xl:block">{f.fiscal_year ? `FY${f.fiscal_year}` : "—"}</div>
      </button>
      {open && <Detail f={f} />}
    </div>
  );
}

export function RedFlagHeader() {
  return (
    <div className="hidden grid-cols-[18px_88px_1fr_150px_110px_70px] gap-3 border-b border-line px-4 py-2 text-[12px] text-ink-3 @3xl:grid">
      <span /><span>Severity</span><span>Finding</span><span>Method</span><span className="text-right">Value</span><span className="text-right">Period</span>
    </div>
  );
}

export function RedFlagList({ flags, showCompany, empty = "No red flags for this selection.", header = true }: {
  flags: RedFlag[]; showCompany?: boolean; empty?: string; header?: boolean;
}) {
  if (!flags.length) return <Empty>{empty}</Empty>;
  return <div className="@container">{header && <RedFlagHeader />}{flags.map((f) => <RedFlagRow key={f.id} f={f} showCompany={showCompany} />)}</div>;
}

const SEV_ORDER = ["critical", "high", "moderate", "low", "informational"];
const DOT: Record<string, string> = { critical: "bg-sev-critical", high: "bg-sev-high", moderate: "bg-sev-moderate", low: "bg-sev-low", informational: "bg-sev-info" };

export function SeverityCounts({ counts, className }: { counts: Record<string, number>; className?: string }) {
  const present = SEV_ORDER.filter((s) => counts[s]);
  if (!present.length) return <span className="text-[12.5px] text-ink-3">None</span>;
  return (
    <span className={cx("inline-flex flex-wrap gap-x-3 gap-y-1 text-[12.5px] text-ink-2", className)}>
      {present.map((s) => (
        <span key={s} className="inline-flex items-center gap-1.5 whitespace-nowrap">
          <span className={cx("h-2 w-2 rounded-full", DOT[s])} /><span className="num text-ink">{counts[s]}</span>{s === "informational" ? "info" : s}
        </span>))}
    </span>
  );
}

/** Compact proportional bar of severity counts (always shown next to the counts as text). */
export function SeverityBar({ counts }: { counts: Record<string, number> }) {
  const total = SEV_ORDER.reduce((a, s) => a + (counts[s] ?? 0), 0);
  if (!total) return <div className="h-1.5 w-full rounded-full bg-elevated" />;
  return (
    <div className="flex h-1.5 w-full gap-[2px] overflow-hidden rounded-full" aria-hidden>
      {SEV_ORDER.filter((s) => counts[s]).map((s) => <div key={s} className={DOT[s]} style={{ width: `${(counts[s] / total) * 100}%` }} />)}
    </div>
  );
}
