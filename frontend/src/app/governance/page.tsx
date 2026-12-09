"use client";

import Link from "next/link";
import { useState } from "react";
import { GovernancePanel } from "@/components/Governance";
import { Card, DataTable, ErrorBox, Loading, PageHeader, SampleBadge, SeverityBadge } from "@/components/ui";
import { useApi } from "@/lib/api";
import { fmtNum, sevRank } from "@/lib/format";

type Row = {
  company_id: number; name: string; symbol: string; is_sample: boolean; industry_group: string;
  latest_pledge_pct: number | null; promoter_holding: number | null; promoter_holding_change_3y: number | null;
  governance_events: number; flags: { title: string; severity: string }[]; top_severity: string | null;
};

export default function GovernancePage() {
  const { data, error, loading } = useApi<{ companies: Row[] }>("/governance/overview");
  const [sel, setSel] = useState<number | null>(null);
  const selected = data?.companies.find((c) => c.company_id === sel);
  return (
    <>
      <PageHeader title="Governance intelligence"
        subtitle="Promoter shareholding and pledging, auditor and board changes, related parties, regulatory actions and litigation — each linked to its disclosure." />
      <ErrorBox error={error} />
      {loading ? <Loading rows={8} /> : data && (
        <Card pad={false} className="mb-6" title="Companies" subtitle="Select a company to open its governance file · sortable">
          <DataTable rows={data.companies} rowKey={(r) => r.company_id} activeKey={sel} onRowClick={(r) => setSel(r.company_id)}
            initialSort={{ key: "sev", dir: "desc" }} maxHeight={420}
            columns={[
              { key: "name", header: "Company", sort: (r) => r.name, render: (r) => (
                <div><span className="text-ink">{r.name}</span> <SampleBadge show={r.is_sample} />
                  <div className="num mt-0.5 text-[12px] text-ink-3">{r.symbol} · <span className="font-sans">{r.industry_group}</span></div></div>) },
              { key: "sev", header: "Highest indicator", sort: (r) => (r.top_severity ? sevRank(r.top_severity) * 100 + r.flags.length : -1), render: (r) => r.top_severity
                ? <div><SeverityBadge severity={r.top_severity} /><div className="mt-0.5 max-w-[340px] truncate text-[12px] text-ink-3">{r.flags[0]?.title}</div></div>
                : <span className="text-[12.5px] text-ink-3">{r.governance_events ? "None triggered" : "No disclosures loaded"}</span> },
              { key: "hold", header: "Promoter holding", align: "right", sort: (r) => r.promoter_holding, render: (r) => <span className="num">{r.promoter_holding !== null ? `${fmtNum(r.promoter_holding, 1)}%` : "—"}</span> },
              { key: "chg", header: "Δ 3 years", align: "right", sort: (r) => r.promoter_holding_change_3y, render: (r) => r.promoter_holding_change_3y === null ? <span className="text-ink-3">—</span>
                : <span className={`num ${r.promoter_holding_change_3y <= -5 ? "text-negative" : "text-ink-2"}`}>{r.promoter_holding_change_3y > 0 ? "+" : ""}{fmtNum(r.promoter_holding_change_3y, 1)} pp</span> },
              { key: "pledge", header: "Pledged", align: "right", sort: (r) => r.latest_pledge_pct, render: (r) => r.latest_pledge_pct === null ? <span className="text-ink-3">—</span>
                : <span className={`num ${r.latest_pledge_pct > 20 ? "text-negative" : "text-ink-2"}`}>{fmtNum(r.latest_pledge_pct, 1)}%</span> },
              { key: "events", header: "Disclosures", align: "right", sort: (r) => r.governance_events, render: (r) => <span className="num text-ink-2">{r.governance_events}</span> },
            ]} />
        </Card>
      )}
      {selected ? (
        <div className="fade-in" key={selected.company_id}>
          <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-[17px] font-semibold text-ink">{selected.name} <span className="num ml-1 text-[13px] font-normal text-ink-3">{selected.symbol}</span></h2>
            <Link className="text-[12.5px] text-accent hover:underline" href={`/companies/${selected.company_id}?tab=governance`}>Open company research page →</Link>
          </div>
          <GovernancePanel companyId={selected.company_id} />
        </div>
      ) : <div className="text-[13px] text-ink-3">Select a company above to see its governance timeline, promoter series, contingent liabilities and entity relationships.</div>}
    </>
  );
}
