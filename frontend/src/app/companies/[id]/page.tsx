"use client";

import { Microscope } from "lucide-react";
import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { BarSeries, TrendChart } from "@/components/charts";
import { CompanyHeader } from "@/components/Company";
import { RatioPanel, StatementsPanel } from "@/components/Financials";
import { GovernancePanel, Timeline } from "@/components/Governance";
import { BenchmarkView, type Benchmark } from "@/components/Peers";
import { RedFlagList, SeverityCounts } from "@/components/RedFlags";
import {
  Badge, Card, Disclaimer, EmptyState, ErrorBox, KpiCard, LinkButton, Loading, Notice, Segmented, Select,
  StatusPill, Tabs,
} from "@/components/ui";
import { useApi } from "@/lib/api";
import { fmtDate, fmtDateTime, fmtUnit, titleCase } from "@/lib/format";
import { METRIC_HELP } from "@/lib/metrics";
import type { Company, DocumentInfo, RedFlag, TimelineItem } from "@/lib/types";

type TrendRow = Record<string, number | null> & { fiscal_year: number };
type Overview = {
  latest_fiscal_year: number | null; consolidation: string; trend: TrendRow[];
  ratio_cards: { code: string; label: string; unit: string; value: number | null; status: string; note: string | null; formula: string; fiscal_year: number; previous: number | null }[];
  red_flags: RedFlag[];
  provenance: Record<string, { source: string; source_type: string; validation_status: string; is_sample: boolean }> | null;
  governance_timeline: TimelineItem[];
  events: { id: number; event_type: string; event_date: string; title: string; source_reference: string | null; extraction_method: string }[];
};

const TABS = ["overview", "financials", "ratios", "flags", "governance", "peers", "documents", "investigations"] as const;
type Tab = (typeof TABS)[number];
type Period = "3" | "5" | "all";

function deltaText(c: Overview["ratio_cards"][number]): { text: string | null; good: boolean | null } {
  const ok = c.status === "valid" || c.status === "approximate";
  if (!ok || c.value === null || c.previous === null) return { text: null, good: null };
  const d = c.value - c.previous;
  const help = METRIC_HELP[c.code];
  const unit = c.unit === "%" ? "pp" : c.unit;
  if (Math.abs(d) < 1e-9) return { text: `0 ${unit}`, good: null };
  return { text: `${d < 0 ? "-" : ""}${fmtUnit(Math.abs(d), unit === "pp" ? "pp" : c.unit)}`, good: help ? (help.higherBetter ? d > 0 : d < 0) : null };
}

function KpiGrid({ cards }: { cards: Overview["ratio_cards"] }) {
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
      {cards.map((c) => {
        const ok = c.status === "valid" || c.status === "approximate";
        const { text, good } = deltaText(c);
        const help = METRIC_HELP[c.code];
        return (
          <KpiCard key={c.code} label={c.label} muted={!ok}
            value={ok ? fmtUnit(c.value, c.unit) : <span className="font-sans text-[15px]">Not available</span>}
            delta={text} good={good} deltaLabel={text ? `vs FY${c.fiscal_year - 1}` : undefined}
            footnote={c.status === "approximate" ? <span className="text-warning" title={c.note ?? ""}>≈ approx.</span> : undefined}
            tooltip={<div className="space-y-1.5"><div className="text-ink">{help?.what ?? c.label}</div>
              <div className="num text-[11.5px]">{c.formula}</div>{help && <div>{help.read}</div>}
              {!ok && <div className="text-warning">{titleCase(c.status)}{c.note ? ` — ${c.note}` : ""}</div>}</div>} />
        );
      })}
    </div>
  );
}

function OverviewTab({ company, cons }: { company: Company; cons: string }) {
  const { data, error, loading } = useApi<Overview>(`/companies/${company.id}/overview?consolidation=${cons}`);
  const peers = useApi<Benchmark>(`/companies/${company.id}/peers?consolidation=${cons}`);
  const [period, setPeriod] = useState<Period>("5");
  const t = useMemo(() => {
    const rows = (data?.trend ?? []).map((r) => ({ ...r, fy: `FY${r.fiscal_year}` }));
    return period === "all" ? rows : rows.slice(-Number(period));
  }, [data, period]);
  if (loading) return <div className="space-y-4"><Loading rows={2} /><Loading rows={6} /></div>;
  if (error) return <ErrorBox error={error} />;
  if (!data || !data.trend.length) return <EmptyState title="No financial statements on this basis">Switch the statement basis above, or import data in Settings.</EmptyState>;
  const counts: Record<string, number> = {};
  data.red_flags.forEach((f) => (counts[f.severity] = (counts[f.severity] ?? 0) + 1));
  return (
    <div className="space-y-6">
      <KpiGrid cards={data.ratio_cards} />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-[15px] font-medium text-ink">Financial trends</h2>
        <Segmented label="Financial period" value={period} onChange={setPeriod}
          options={[{ value: "3", label: "3Y" }, { value: "5", label: "5Y" }, { value: "all", label: `All (${data.trend.length}Y)` }]} />
      </div>
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Revenue, EBITDA and net profit" subtitle="INR crore">
          <TrendChart data={t} xKey="fy" unit="INR crore" height={240}
            series={[{ key: "revenue", label: "Revenue" }, { key: "ebitda", label: "EBITDA" }, { key: "net_profit", label: "Net profit" }]} />
        </Card>
        <Card title="Operating cash flow vs net profit" subtitle="INR crore — a widening gap means profit is not converting to cash">
          <TrendChart data={t} xKey="fy" unit="INR crore" height={240} zeroLine
            series={[{ key: "net_profit", label: "Net profit" }, { key: "operating_cash_flow", label: "Operating cash flow" }]} />
        </Card>
        <Card title="Free cash flow" subtitle="Operating cash flow − capex, INR crore · negative years highlighted">
          <BarSeries data={t} xKey="fy" yKey="free_cash_flow" label="Free cash flow" unit="INR crore" height={220}
            highlight={(r) => (r.free_cash_flow as number) < 0} />
        </Card>
        <Card title="Profitability and returns" subtitle="Percent">
          <TrendChart data={t} xKey="fy" unit="%" height={220}
            series={[{ key: "ebitda_margin", label: "EBITDA margin" }, { key: "net_profit_margin", label: "Net margin" },
              { key: "roce", label: "ROCE" }, { key: "roe", label: "ROE" }]} />
        </Card>
        <Card title="Debt and leverage" subtitle="Total debt (INR crore) and debt-to-equity (x) — shown on separate axes" className="xl:col-span-2">
          <div className="grid gap-6 md:grid-cols-2">
            <BarSeries data={t} xKey="fy" yKey="total_debt" label="Total debt" unit="INR crore" height={190} />
            <TrendChart data={t} xKey="fy" unit="x" height={190} series={[{ key: "debt_to_equity", label: "Debt-to-equity" }]} />
          </div>
        </Card>
      </div>

      <div className="grid gap-6 xl:grid-cols-[1.5fr_1fr]">
        <Card title={`Red flags · FY${data.latest_fiscal_year} and governance`} pad={false} actions={<SeverityCounts counts={counts} />}>
          <RedFlagList flags={data.red_flags} empty="No indicators for the latest period." />
        </Card>
        <div className="space-y-6">
          <Card title="Peer snapshot" subtitle={peers.data ? `${peers.data.companies.length - 1} peers · FY${peers.data.fiscal_year} · ${peers.data.consolidation}` : undefined} pad={false}>
            {peers.data ? (
              <table className="dt">
                <thead><tr><th>Metric</th><th className="r">{company.nse_symbol}</th><th className="r">Peer median</th></tr></thead>
                <tbody>{peers.data.table.slice(0, 8).map((r) => {
                  const v = r.values[String(company.id)];
                  return <tr key={r.metric}><td className="text-ink-2">{r.label}</td>
                    <td className="r num">{v && (v.status === "valid" || v.status === "approximate") ? fmtUnit(v.value, r.unit) : "—"}</td>
                    <td className="r num text-ink-3">{fmtUnit(r.median, r.unit)}</td></tr>;
                })}</tbody>
              </table>
            ) : <div className="p-4"><Loading rows={4} /></div>}
          </Card>
          <Card title="Governance and disclosures">
            {data.governance_timeline.length ? <Timeline items={data.governance_timeline.slice(0, 5)} />
              : <div className="text-[13px] text-ink-3">No governance disclosures recorded for this company.</div>}
          </Card>
        </div>
      </div>

      <Card title="Recent corporate events" pad={false}>
        {data.events.length ? (
          <table className="dt">
            <tbody>{data.events.map((e) => (
              <tr key={e.id}><td className="num w-[120px] whitespace-nowrap text-ink-3">{fmtDate(e.event_date)}</td>
                <td><Badge>{titleCase(e.event_type)}</Badge></td><td className="text-ink">{e.title}</td>
                <td className="text-[12px] text-ink-3">{e.source_reference}</td></tr>))}
            </tbody>
          </table>
        ) : <div className="px-[18px] py-6 text-[13px] text-ink-3">No events recorded.</div>}
      </Card>
      {data.provenance && (
        <p className="text-[12px] text-ink-3">
          Data provenance FY{data.latest_fiscal_year}: {Object.entries(data.provenance).map(([k, p]) => `${k} — ${p.source} (${p.validation_status})`).join(" · ")}
        </p>
      )}
    </div>
  );
}

function FlagsTab({ companyId }: { companyId: number }) {
  const [cat, setCat] = useState("");
  const [latest, setLatest] = useState("false");
  const { data, error, loading } = useApi<{ red_flags: RedFlag[] }>(`/companies/${companyId}/red-flags?latest_only=${latest}${cat ? `&category=${cat}` : ""}`);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <Select label="Detection method" value={cat} onChange={setCat} options={[{ value: "", label: "All methods" },
          ...["financial", "statistical", "ml", "peer", "governance", "data_quality"].map((c) => ({ value: c, label: { financial: "Rule-based", ml: "Machine learning", data_quality: "Data validation" }[c] ?? titleCase(c) }))]} />
        <Segmented label="Periods" value={latest} onChange={setLatest} options={[{ value: "false", label: "All years" }, { value: "true", label: "Latest period" }]} />
        <Link href={`/red-flags?company=${companyId}`} className="ml-auto self-center text-[12.5px] text-accent hover:underline">Open in Red Flags workspace</Link>
      </div>
      <ErrorBox error={error} />
      {loading ? <Loading rows={6} /> : <Card pad={false}><RedFlagList flags={data?.red_flags ?? []} /></Card>}
      <Disclaimer />
    </div>
  );
}

function DocumentsTab({ companyId }: { companyId: number }) {
  const { data, loading } = useApi<{ documents: DocumentInfo[] }>(`/companies/${companyId}/documents`);
  const ev = useApi<{ events: Overview["events"] }>(`/companies/${companyId}/events`);
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Card title="Documents" pad={false} actions={<Link href={`/documents?company=${companyId}`} className="text-[12.5px] text-accent hover:underline">Upload or ask</Link>}>
        {loading ? <div className="p-4"><Loading rows={3} /></div> : data?.documents.length ? (
          <table className="dt"><thead><tr><th>Document</th><th>Type</th><th className="r">FY</th><th className="r">Pages</th></tr></thead>
            <tbody>{data.documents.map((d) => (
              <tr key={d.id}><td><Link href={`/documents/${d.id}`} className="text-ink hover:text-accent">{d.filename}</Link></td>
                <td className="text-ink-2">{titleCase(d.doc_type)}</td><td className="r num">{d.fiscal_year ?? "—"}</td><td className="r num">{d.page_count}</td></tr>))}
            </tbody></table>
        ) : <EmptyState title="No documents for this company" action={<LinkButton variant="secondary" href={`/documents?company=${companyId}`}>Upload an annual report</LinkButton>}>
          Uploading an annual report enables auditor-observation extraction and the document agent.</EmptyState>}
      </Card>
      <Card title="Corporate events" pad={false} actions={<Link href={`/events?company=${companyId}`} className="text-[12.5px] text-accent hover:underline">Add event</Link>}>
        {ev.data?.events.length ? (
          <table className="dt"><tbody>{ev.data.events.map((e) => (
            <tr key={e.id}><td className="num w-[110px] whitespace-nowrap text-ink-3">{fmtDate(e.event_date)}</td>
              <td><div className="text-ink">{e.title}</div><div className="mt-0.5 text-[12px] text-ink-3">{titleCase(e.event_type)} · {e.source_reference} · {e.extraction_method}</div></td></tr>))}
          </tbody></table>
        ) : <div className="px-[18px] py-6 text-[13px] text-ink-3">No events recorded.</div>}
      </Card>
    </div>
  );
}

function InvestigationsTab({ companyId }: { companyId: number }) {
  const { data, loading } = useApi<{ investigations: { id: string; type: string; question: string | null; status: string; created_at: string; findings: number; llm_calls: number }[] }>(`/investigations?company_id=${companyId}`);
  if (loading) return <Loading rows={4} />;
  return (
    <Card pad={false}>
      {data?.investigations.length ? (
        <table className="dt"><thead><tr><th>Started</th><th>Type</th><th>Question</th><th>Status</th><th className="r">Findings</th><th className="r">Gemini calls</th></tr></thead>
          <tbody>{data.investigations.map((i) => (
            <tr key={i.id}><td className="num whitespace-nowrap"><Link className="text-accent hover:underline" href={`/investigations/${i.id}`}>{fmtDateTime(i.created_at)}</Link></td>
              <td className="text-ink-2">{titleCase(i.type)}</td><td className="max-w-[460px] truncate text-ink-2">{i.question ?? "—"}</td><td><StatusPill status={i.status} /></td>
              <td className="r num">{i.findings}</td><td className="r num">{i.llm_calls}</td></tr>))}
          </tbody></table>
      ) : <EmptyState icon={<Microscope size={20} />} title="No investigations yet" action={<LinkButton href={`/investigations/new?company=${companyId}`}>Investigate</LinkButton>} />}
    </Card>
  );
}

function PeersTab({ companyId, cons }: { companyId: number; cons: string }) {
  const { data, error, loading } = useApi<Benchmark>(`/companies/${companyId}/peers?consolidation=${cons}`);
  if (loading) return <Loading rows={6} />;
  if (error) return <ErrorBox error={error} />;
  return data ? <BenchmarkView data={data} focusId={companyId} /> : null;
}

function CompanyPageInner() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const { data: c, error, loading } = useApi<Company>(`/companies/${id}`);
  const wl = useApi<{ companies: { id: number }[] }>("/watchlist");
  const [cons, setCons] = useState("consolidated");
  const tabParam = params.get("tab") as Tab | null;
  const tab: Tab = tabParam && (TABS as readonly string[]).includes(tabParam) ? tabParam : "overview";
  const setTab = (t: Tab) => router.replace(`${pathname}${t === "overview" ? "" : `?tab=${t}`}`, { scroll: false });
  if (loading) return <Loading rows={8} />;
  if (error || !c) return <ErrorBox error={error ?? new Error("Company not found")} />;
  const basis = c.consolidations?.includes(cons) ? cons : c.consolidations?.[0] ?? "consolidated";
  const watched = !!wl.data?.companies.some((x) => x.id === c.id);
  return (
    <>
      <CompanyHeader c={c} basis={basis} onBasis={setCons} watched={watched} key={String(watched)} />
      {c.data_note && <div className="-mt-3 mb-5"><Notice tone={c.is_sample ? "warn" : "info"}>{c.data_note}</Notice></div>}
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        { id: "overview", label: "Overview" }, { id: "financials", label: "Financial Statements" }, { id: "ratios", label: "Ratios" },
        { id: "flags", label: <span className="inline-flex items-center gap-1.5">Red Flags{c.flag_counts.critical || c.flag_counts.high ? <span className="num rounded bg-critical/15 px-1 text-[11px] text-critical">{(c.flag_counts.critical ?? 0) + (c.flag_counts.high ?? 0)}</span> : null}</span> },
        { id: "governance", label: "Governance" }, { id: "peers", label: "Peers" },
        { id: "documents", label: "Documents & Events" }, { id: "investigations", label: "Investigations" },
      ]} />
      <div className="fade-in" key={tab + basis}>
        {tab === "overview" && <OverviewTab company={c} cons={basis} />}
        {tab === "financials" && <StatementsPanel companyId={c.id} consolidation={basis} />}
        {tab === "ratios" && <RatioPanel companyId={c.id} consolidation={basis} />}
        {tab === "flags" && <FlagsTab companyId={c.id} />}
        {tab === "governance" && <GovernancePanel companyId={c.id} />}
        {tab === "peers" && <PeersTab companyId={c.id} cons={basis} />}
        {tab === "documents" && <DocumentsTab companyId={c.id} />}
        {tab === "investigations" && <InvestigationsTab companyId={c.id} />}
      </div>
    </>
  );
}

// Route params are runtime data: stream them inside a Suspense boundary (Cache Components).
export default function CompanyPage() {
  return <Suspense fallback={<Loading rows={8} />}><CompanyPageInner /></Suspense>;
}
