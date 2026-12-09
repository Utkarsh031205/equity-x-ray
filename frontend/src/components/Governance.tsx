"use client";

import { FileText } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { fmtDate, fmtNum, titleCase } from "@/lib/format";
import type { RedFlag, TimelineItem } from "@/lib/types";
import { BarSeries, TrendChart } from "./charts";
import { RedFlagList } from "./RedFlags";
import { Card, EmptyState, ErrorBox, KpiCard, Loading, Segmented, cx } from "./ui";

type Point = { period: string; value: number; source_reference: string };
type Gov = {
  timeline: TimelineItem[];
  series: Record<string, Point[]>;
  findings: RedFlag[];
  graph: { nodes: { id: number; type: string; name: string }[]; edges: { from: number; to: number; type: string; start: string | null; end: string | null; source_reference: string | null }[] };
};

/** Governance categories used for filtering and the timeline marker colour (always alongside a text label). */
export const GOV_CATEGORY: Record<string, { label: string; dot: string }> = {
  auditor_resignation: { label: "Auditor", dot: "bg-sev-critical" },
  auditor_qualification: { label: "Auditor", dot: "bg-sev-high" },
  auditor_appointment: { label: "Auditor", dot: "bg-ink-3" },
  independent_director_resignation: { label: "Board & management", dot: "bg-sev-moderate" },
  management_change: { label: "Board & management", dot: "bg-sev-moderate" },
  related_party_transaction: { label: "Related parties", dot: "bg-accent" },
  regulatory_action: { label: "Regulatory & legal", dot: "bg-sev-high" },
  regulatory_investigation: { label: "Regulatory & legal", dot: "bg-sev-high" },
  litigation: { label: "Regulatory & legal", dot: "bg-sev-moderate" },
  subsidiary: { label: "Group structure", dot: "bg-ink-3" },
};
const catOf = (t: string) => GOV_CATEGORY[t]?.label ?? "Corporate events";

export function Timeline({ items, showCompany }: { items: (TimelineItem & { company_name?: string; company_id?: number })[]; showCompany?: boolean }) {
  if (!items.length) return <div className="py-6 text-[13px] text-ink-3">No disclosures recorded.</div>;
  return (
    <ol className="relative ml-1 border-l border-line">
      {items.map((t, i) => (
        <li key={i} className="relative mb-4 pl-5 last:mb-0">
          <span className={cx("absolute -left-[5px] top-[7px] h-[9px] w-[9px] rounded-full ring-4 ring-card", GOV_CATEGORY[t.type]?.dot ?? "bg-ink-3")} />
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[12px]">
            <span className="num text-ink-2">{fmtDate(t.date)}</span>
            <span className="text-ink-3">{catOf(t.type)} · {titleCase(t.type)}</span>
            {showCompany && t.company_id && <Link className="text-ink-2 hover:text-accent" href={`/companies/${t.company_id}`}>{t.company_name}</Link>}
          </div>
          <div className="mt-0.5 text-[13.5px] text-ink">{t.title}</div>
          {t.description && <div className="mt-0.5 text-[12.5px] text-ink-2">{t.description}</div>}
          <div className="mt-1 flex flex-wrap items-center gap-x-2 text-[12px] text-ink-3">
            <span>Source: {String(t.source.source_reference ?? "—")}{t.source.page && !String(t.source.source_reference ?? "").includes("p.") ? ` · p.${t.source.page}` : ""}</span>
            {t.source.document_id ? <Link className="inline-flex items-center gap-1 text-accent hover:underline" href={`/documents/${t.source.document_id}?page=${t.source.page ?? 1}`}><FileText size={11} />Open</Link> : null}
            {t.source.source_url ? <a className="text-accent hover:underline" href={String(t.source.source_url)} target="_blank" rel="noreferrer">Link</a> : null}
          </div>
        </li>
      ))}
    </ol>
  );
}

function last(points?: Point[]) {
  return points?.length ? points[points.length - 1] : undefined;
}

export function GovernancePanel({ companyId }: { companyId: number }) {
  const { data, error, loading } = useApi<Gov>(`/companies/${companyId}/governance`);
  const [cat, setCat] = useState("all");
  if (loading) return <Loading rows={8} />;
  if (error) return <ErrorBox error={error} />;
  if (!data) return null;
  const s = data.series;
  const hold = s.promoter_holding ?? [], pledge = s.promoter_pledge ?? [];
  const cl = s.contingent_liabilities ?? [], rpt = s.related_party_transactions ?? [];
  const govEvents = data.timeline.filter((t) => t.kind === "governance");
  const hasAny = hold.length || pledge.length || govEvents.length || cl.length || rpt.length;
  if (!hasAny) return (
    <EmptyState title="No governance disclosures loaded for this company">
      Shareholding patterns, pledges, auditor reports and Reg. 30 disclosures have not been imported. Upload an annual report
      or add events with their sources to populate this view.
    </EmptyState>);
  const holdChange = hold.length > 3 ? hold[hold.length - 1].value - hold[hold.length - 4].value : null;
  const cats = ["all", ...Array.from(new Set(data.timeline.map((t) => catOf(t.type))))];
  const shown = cat === "all" ? data.timeline : data.timeline.filter((t) => catOf(t.type) === cat);
  const auditorEvents = govEvents.filter((t) => t.type.startsWith("auditor_") && t.type !== "auditor_appointment").length;
  const boardEvents = govEvents.filter((t) => ["independent_director_resignation", "management_change"].includes(t.type)).length;
  const nodeName = (id: number) => data.graph.nodes.find((n) => n.id === id)?.name ?? `#${id}`;
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <KpiCard label="Promoter holding" value={last(hold) ? `${fmtNum(last(hold)!.value, 1)}%` : "—"}
          delta={holdChange !== null ? `${holdChange < 0 ? "-" : ""}${fmtNum(Math.abs(holdChange), 1)} pp` : null} deltaLabel="over 3 years"
          good={holdChange === null ? null : holdChange >= 0} tooltip="Share of equity held by promoters and the promoter group." />
        <KpiCard label="Promoter shares pledged" value={last(pledge) ? `${fmtNum(last(pledge)!.value, 1)}%` : "—"}
          deltaLabel="of promoter holding" good={null}
          tooltip="SEBI SAST Reg. 31 requires disclosure of reasons when encumbrance exceeds 50% of promoter holding or 20% of share capital." />
        <KpiCard label="Auditor events" value={auditorEvents} deltaLabel="resignations & qualifications" good={null}
          tooltip="Mid-term auditor resignations and modified opinions are among the strongest governance signals." />
        <KpiCard label="Board & management changes" value={boardEvents} deltaLabel="ID resignations & CXO changes" good={null}
          tooltip="Clusters of independent-director or CFO exits can precede reporting problems." />
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Promoter holding and pledging" subtitle="% of equity · % of promoter holding encumbered">
          {hold.length || pledge.length ? (
            <div className="grid gap-4 md:grid-cols-2">
              <TrendChart data={hold.map((h) => ({ p: h.period, v: h.value }))} xKey="p" series={[{ key: "v", label: "Promoter holding" }]} unit="%" height={170} />
              <TrendChart data={pledge.map((h) => ({ p: h.period, v: h.value }))} xKey="p" series={[{ key: "v", label: "Pledged" }]} unit="%" height={170} />
            </div>
          ) : <div className="py-8 text-center text-[13px] text-ink-3">No shareholding pattern data.</div>}
        </Card>
        <Card title="Contingent liabilities and related-party transactions" subtitle="INR crore, from financial statement notes">
          {cl.length || rpt.length ? (
            <div className="grid gap-4 md:grid-cols-2">
              <BarSeries data={cl.map((h) => ({ p: h.period, v: h.value }))} xKey="p" yKey="v" label="Contingent liabilities" unit="INR crore" height={170} />
              <BarSeries data={rpt.map((h) => ({ p: h.period, v: h.value }))} xKey="p" yKey="v" label="Related-party transactions" unit="INR crore" height={170} />
            </div>
          ) : <div className="py-8 text-center text-[13px] text-ink-3">Not reported by the data source for this company.</div>}
        </Card>
      </div>

      <div className="grid gap-6 xl:grid-cols-[1.15fr_1fr]">
        <Card title="Governance findings" subtitle="Deterministic rules over disclosures" pad={false}>
          <RedFlagList flags={data.findings} empty="No governance indicators triggered." />
        </Card>
        <Card title="Chronological timeline" pad={false}
          actions={<Segmented label="Category" value={cat} onChange={setCat} options={cats.slice(0, 5).map((c) => ({ value: c, label: c === "all" ? "All" : c.split(" ")[0] }))} />}>
          <div className="max-h-[640px] overflow-y-auto p-[18px]"><Timeline items={shown} /></div>
        </Card>
      </div>

      {data.graph.edges.length > 0 && (
        <Card title="Entity relationships" subtitle="Graph-ready node/edge model (exportable to Neo4j)" pad={false}>
          <table className="dt">
            <thead><tr><th>From</th><th>Relationship</th><th>To</th><th>Period</th><th>Source</th></tr></thead>
            <tbody>{data.graph.edges.map((e, i) => (
              <tr key={i}><td className="text-ink">{nodeName(e.from)}</td><td className="text-ink-2">{titleCase(e.type)}</td><td className="text-ink">{nodeName(e.to)}</td>
                <td className="num text-ink-3">{e.start ?? "—"}{e.end ? ` → ${e.end}` : ""}</td><td className="text-[12px] text-ink-3">{e.source_reference}</td></tr>))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
