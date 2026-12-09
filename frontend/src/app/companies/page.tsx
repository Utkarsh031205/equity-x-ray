"use client";

import { Search } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { WatchButton } from "@/components/Company";
import { SeverityCounts } from "@/components/RedFlags";
import { Card, DataTable, EmptyState, ErrorBox, Loading, PageHeader, SampleBadge, Segmented, Select, inputCls } from "@/components/ui";
import { useApi } from "@/lib/api";
import type { Company } from "@/lib/types";

const riskScore = (c: Record<string, number>) => (c.critical ?? 0) * 9 + (c.high ?? 0) * 3 + (c.moderate ?? 0);

export default function CompaniesPage() {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [industry, setIndustry] = useState("");
  const [kind, setKind] = useState<"all" | "real" | "sample">("all");
  useEffect(() => { const t = setTimeout(() => setDebounced(q), 200); return () => clearTimeout(t); }, [q]);
  const { data, error, loading } = useApi<{ companies: Company[] }>(`/companies?limit=100&q=${encodeURIComponent(debounced)}`);
  const wl = useApi<{ companies: { id: number }[] }>("/watchlist");
  const watched = new Set(wl.data?.companies.map((c) => c.id) ?? []);
  const industries = useMemo(() => Array.from(new Set((data?.companies ?? []).map((c) => c.industry_group).filter(Boolean) as string[])).sort(), [data]);
  const rows = (data?.companies ?? []).filter((c) => (!industry || c.industry_group === industry) &&
    (kind === "all" || (kind === "sample" ? c.is_sample : !c.is_sample)));
  return (
    <>
      <PageHeader title="Companies" subtitle="Search by name, NSE symbol, BSE code or ISIN. Fuzzy matching tolerates typos." />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative w-[340px]">
          <Search size={14} className="pointer-events-none absolute left-3 top-[10px] text-ink-3" />
          <input autoFocus aria-label="Search companies" className={inputCls + " pl-8"} placeholder="e.g. Maruti, TCS, DEMO-SHIL, cement…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <Select label="Industry" value={industry} onChange={setIndustry} options={[{ value: "", label: "All industries" }, ...industries.map((i) => ({ value: i, label: i }))]} />
        <Segmented label="Dataset" value={kind} onChange={setKind} options={[{ value: "all", label: "All" }, { value: "real", label: "NSE-listed" }, { value: "sample", label: "Sample" }]} />
      </div>
      <ErrorBox error={error} />
      {loading && !data ? <Loading rows={10} /> : (
        <Card pad={false}>
          <DataTable rows={rows} rowKey={(c) => c.id} initialSort={{ key: "risk", dir: "desc" }}
            empty={<EmptyState title={`No companies match “${debounced}”`}>Try a ticker or part of the name.</EmptyState>}
            columns={[
              { key: "name", header: "Company", sort: (c) => c.name, render: (c) => (
                <div><Link href={`/companies/${c.id}`} className="font-medium text-ink hover:text-accent">{c.name}</Link>
                  <div className="num mt-0.5 flex items-center gap-2 text-[12px] text-ink-3">{c.nse_symbol}<SampleBadge show={c.is_sample} /></div></div>) },
              { key: "industry", header: "Industry", sort: (c) => c.industry_group ?? "", render: (c) => <div><div className="text-ink-2">{c.industry_group ?? "—"}</div><div className="text-[12px] text-ink-3">{c.sector}</div></div> },
              { key: "risk", header: "Indicators (latest period)", sort: (c) => riskScore(c.flag_counts), render: (c) => <SeverityCounts counts={c.flag_counts} /> },
              { key: "fy", header: "Latest", align: "right", sort: (c) => c.latest_fiscal_year, render: (c) => <span className="num text-ink-2">{c.latest_fiscal_year ? `FY${c.latest_fiscal_year}` : "—"}</span> },
              { key: "docs", header: "Docs", align: "right", sort: (c) => c.documents, render: (c) => <span className="num text-ink-2">{c.documents}</span> },
              { key: "inv", header: "Investigations", align: "right", sort: (c) => c.investigations, render: (c) => <span className="num text-ink-2">{c.investigations}</span> },
              { key: "w", header: "", render: (c) => <WatchButton key={String(watched.has(c.id))} size="sm" companyId={c.id} watched={watched.has(c.id)} /> },
            ]} />
        </Card>
      )}
    </>
  );
}
