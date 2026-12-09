"use client";

import { Star } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { CompanyPicker } from "@/components/CompanyPicker";
import { WatchButton } from "@/components/Company";
import { SeverityBar, SeverityCounts } from "@/components/RedFlags";
import { Card, DataTable, EmptyState, ErrorBox, LinkButton, Loading, PageHeader, SampleBadge } from "@/components/ui";
import { post, useApi } from "@/lib/api";
import { sevRank } from "@/lib/format";
import type { Company } from "@/lib/types";

type Row = Company & { risk_summary: string; added_at: string };

const riskScore = (c: Record<string, number>) => (c.critical ?? 0) * 9 + (c.high ?? 0) * 3 + (c.moderate ?? 0);

export default function WatchlistPage() {
  const { data, error, loading, reload } = useApi<{ companies: Row[] }>("/watchlist");
  const [adding, setAdding] = useState<Company | null>(null);
  const add = async (c: Company) => { setAdding(c); await post("/watchlist", { company_id: c.id }); setAdding(null); reload(); };
  return (
    <>
      <PageHeader title="Watchlist" subtitle="Companies you follow, with their current risk profile."
        actions={<CompanyPicker value={adding} onChange={add} placeholder="Add a company to the watchlist…" />} />
      <ErrorBox error={error} />
      {loading ? <Loading rows={5} /> : (
        <Card pad={false}>
          <DataTable rows={data?.companies ?? []} rowKey={(r) => r.id}
            initialSort={{ key: "risk", dir: "desc" }}
            empty={<EmptyState icon={<Star size={20} />} title="No companies on your watchlist"
              action={<LinkButton href="/companies" variant="secondary">Browse companies</LinkButton>}>
              Use the search above, or the Watch button on any company page.</EmptyState>}
            columns={[
              { key: "name", header: "Company", sort: (r) => r.name, render: (r) => (
                <div><Link href={`/companies/${r.id}`} className="text-ink hover:text-accent">{r.name}</Link>
                  <div className="num mt-0.5 flex items-center gap-2 text-[12px] text-ink-3">{r.nse_symbol}<SampleBadge show={r.is_sample} /></div></div>) },
              { key: "industry", header: "Industry", sort: (r) => r.industry_group ?? "", render: (r) => <span className="text-ink-2">{r.industry_group}</span> },
              { key: "risk", header: "Risk summary", sort: (r) => riskScore(r.flag_counts), render: (r) => (
                <div className="min-w-[180px]"><div className="mb-1.5 text-[12.5px] text-ink">{r.risk_summary}</div><SeverityBar counts={r.flag_counts} /></div>) },
              { key: "flags", header: "Indicators (latest period)", sort: (r) => sevRank(r.top_severity ?? ""), render: (r) => <SeverityCounts counts={r.flag_counts} /> },
              { key: "fy", header: "Latest period", align: "right", sort: (r) => r.latest_fiscal_year, render: (r) => <span className="num text-ink-2">FY{r.latest_fiscal_year}</span> },
              { key: "docs", header: "Docs", align: "right", sort: (r) => r.documents, render: (r) => <span className="num text-ink-2">{r.documents}</span> },
              { key: "w", header: "", render: (r) => <WatchButton size="sm" companyId={r.id} watched onChange={() => reload()} /> },
            ]} />
        </Card>
      )}
    </>
  );
}
