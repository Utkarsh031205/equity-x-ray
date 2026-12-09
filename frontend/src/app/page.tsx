"use client";

import { ArrowRight, FileText, Microscope, Star } from "lucide-react";
import Link from "next/link";
import { WatchButton } from "@/components/Company";
import { RedFlagList, SeverityBar, SeverityCounts } from "@/components/RedFlags";
import {
  Card, Disclaimer, EmptyState, ErrorBox, LinkButton, Loading, PageHeader, SampleBadge, Stat, StatRow, StatusPill,
} from "@/components/ui";
import { useApi } from "@/lib/api";
import { fmtDateTime, titleCase } from "@/lib/format";
import type { Company, RedFlag } from "@/lib/types";

type Attention = { company_id: number; name: string; symbol: string; is_sample: boolean; counts: Record<string, number>; score: number; latest_fiscal_year: number | null };
type Dash = {
  counts: { companies: number; sample_companies: number; documents: number; investigations: number; investigations_completed: number; flags_by_severity: Record<string, number> };
  attention: Attention[]; top_flags: RedFlag[]; watched_ids: number[];
  recent_investigations: { id: string; company_name: string; status: string; type: string; question: string | null; created_at: string }[];
  recent_documents: { id: number; filename: string; company_name: string | null; doc_type: string | null; fiscal_year: number | null; status: string; is_sample: boolean; uploaded_at: string }[];
  usage: { configured: boolean; model: string; today: { generate_requests: number; embed_requests: number }; limits: { daily_request_budget: number } };
};
type Watched = Company & { risk_summary: string };

const viewAll = (href: string, label = "View all") => (
  <Link href={href} className="inline-flex items-center gap-1 text-[12.5px] text-ink-3 hover:text-ink">{label}<ArrowRight size={12} /></Link>
);

function QuotaBar({ used, budget }: { used: number; budget: number }) {
  const pct = Math.min(100, (used / Math.max(1, budget)) * 100);
  return (
    <div className="mt-2.5 h-1 w-full overflow-hidden rounded-full bg-elevated" role="progressbar" aria-valuenow={used} aria-valuemax={budget}>
      <div className={pct > 85 ? "h-full bg-critical" : pct > 60 ? "h-full bg-warning" : "h-full bg-accent"} style={{ width: `${pct}%` }} />
    </div>
  );
}

export default function DashboardPage() {
  const { data, error, loading } = useApi<Dash>("/dashboard");
  const wl = useApi<{ companies: Watched[] }>("/watchlist");
  const watched = new Set(data?.watched_ids ?? []);
  return (
    <>
      <PageHeader title="Dashboard" subtitle="Research workspace overview — latest reporting period and governance across tracked companies."
        actions={<LinkButton href="/investigations/new"><Microscope size={14} />New investigation</LinkButton>} />
      {loading && <Loading rows={6} />}
      <ErrorBox error={error} />
      {data && (
        <div className="space-y-6">
          <StatRow cols={5}>
            <Stat label="Companies tracked" value={data.counts.companies}
              sub={`${data.counts.companies - data.counts.sample_companies} NSE-listed · ${data.counts.sample_companies} sample`} />
            <Stat label="Critical & high flags" value={(data.counts.flags_by_severity.critical ?? 0) + (data.counts.flags_by_severity.high ?? 0)}
              sub={`${data.counts.flags_by_severity.critical ?? 0} critical · ${data.counts.flags_by_severity.high ?? 0} high`} />
            <Stat label="Documents indexed" value={data.counts.documents} sub="with page-level citations" />
            <Stat label="Investigations completed" value={data.counts.investigations_completed} sub={`${data.counts.investigations} started`} />
            <div className="rounded-[10px] border border-line bg-card px-4 py-3.5">
              <div className="text-[12.5px] text-ink-2">Gemini requests today</div>
              <div className="num mt-2 text-[24px] font-medium leading-none text-ink">
                {data.usage.today.generate_requests}<span className="text-[14px] text-ink-3"> / {data.usage.limits.daily_request_budget}</span>
              </div>
              <QuotaBar used={data.usage.today.generate_requests} budget={data.usage.limits.daily_request_budget} />
            </div>
          </StatRow>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card title="Watchlist" subtitle="Companies you are following" pad={false} actions={viewAll("/watchlist")}>
              {wl.loading ? <div className="p-4"><Loading rows={3} /></div> : wl.data?.companies.length ? (
                <table className="dt">
                  <thead><tr><th>Company</th><th>Risk</th><th>Indicators</th><th className="r">Latest</th></tr></thead>
                  <tbody>{wl.data.companies.slice(0, 6).map((c) => (
                    <tr key={c.id}>
                      <td><Link href={`/companies/${c.id}`} className="text-ink hover:text-accent">{c.name}</Link>
                        <div className="num mt-0.5 flex items-center gap-2 text-[12px] text-ink-3">{c.nse_symbol}<SampleBadge show={c.is_sample} /></div></td>
                      <td className="text-[12.5px] text-ink-2">{c.risk_summary}</td>
                      <td className="min-w-[160px]"><SeverityCounts counts={c.flag_counts} /></td>
                      <td className="r num text-ink-2">FY{c.latest_fiscal_year}</td>
                    </tr>))}
                  </tbody>
                </table>
              ) : (
                <EmptyState icon={<Star size={20} />} title="Your watchlist is empty"
                  action={<LinkButton href="/companies" variant="secondary">Browse companies</LinkButton>}>
                  Star companies from the list on the right or from any company page.
                </EmptyState>
              )}
            </Card>
            <Card title="Companies requiring attention" subtitle="Ranked by moderate-and-above indicators in the latest period" pad={false}>
              <table className="dt">
                <tbody>{data.attention.slice(0, 7).map((a) => (
                  <tr key={a.company_id}>
                    <td className="w-[44%]"><Link href={`/companies/${a.company_id}`} className="text-ink hover:text-accent">{a.name}</Link>
                      <div className="num mt-0.5 flex items-center gap-2 text-[12px] text-ink-3">{a.symbol}<SampleBadge show={a.is_sample} /></div></td>
                    <td><SeverityCounts counts={a.counts} /><div className="mt-1.5 max-w-[200px]"><SeverityBar counts={a.counts} /></div></td>
                    <td className="r num text-ink-3">FY{a.latest_fiscal_year}</td>
                    <td className="w-8"><WatchButton size="sm" companyId={a.company_id} watched={watched.has(a.company_id)} onChange={() => wl.reload()} /></td>
                  </tr>))}
                </tbody>
              </table>
            </Card>
          </div>

          <Card title="Highest-severity indicators" subtitle="Prioritised across tracked companies · expand a row for evidence, baseline and source" pad={false}
            actions={viewAll("/red-flags", "All red flags")}>
            <RedFlagList flags={data.top_flags.slice(0, 8)} showCompany />
          </Card>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card title="Recent investigations" pad={false} actions={viewAll("/investigations", "History")}>
              {data.recent_investigations.length ? (
                <table className="dt">
                  <tbody>{data.recent_investigations.map((i) => (
                    <tr key={i.id}>
                      <td><Link className="text-ink hover:text-accent" href={`/investigations/${i.id}`}>{i.company_name}</Link>
                        <div className="mt-0.5 max-w-[340px] truncate text-[12px] text-ink-3">{titleCase(i.type)} · {i.question ?? "no specific question"}</div></td>
                      <td><StatusPill status={i.status} /></td>
                      <td className="r num whitespace-nowrap text-[12.5px] text-ink-3">{fmtDateTime(i.created_at)}</td>
                    </tr>))}
                  </tbody>
                </table>
              ) : <EmptyState icon={<Microscope size={20} />} title="No investigations yet" action={<LinkButton href="/investigations/new" variant="secondary">Start one</LinkButton>} />}
            </Card>
            <Card title="Recently added documents" pad={false} actions={viewAll("/documents", "Library")}>
              {data.recent_documents.length ? (
                <table className="dt">
                  <tbody>{data.recent_documents.map((d) => (
                    <tr key={d.id}>
                      <td><Link className="flex items-center gap-2 text-ink hover:text-accent" href={`/documents/${d.id}`}><FileText size={13} className="shrink-0 text-ink-3" /><span className="truncate">{d.filename}</span></Link>
                        <div className="mt-0.5 flex items-center gap-2 text-[12px] text-ink-3">{d.company_name ?? "Unlinked"} · {titleCase(d.doc_type)}{d.fiscal_year ? ` · FY${d.fiscal_year}` : ""}<SampleBadge show={d.is_sample} /></div></td>
                      <td className="r"><StatusPill status={d.status} /></td>
                    </tr>))}
                  </tbody>
                </table>
              ) : <EmptyState icon={<FileText size={20} />} title="No documents" action={<LinkButton href="/documents" variant="secondary">Upload</LinkButton>} />}
            </Card>
          </div>
          <Disclaimer />
        </div>
      )}
    </>
  );
}
