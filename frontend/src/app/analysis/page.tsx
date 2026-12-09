"use client";

import Link from "next/link";
import { useState } from "react";
import { CompanyPicker } from "@/components/CompanyPicker";
import { ConsolidationToggle, RatioPanel, StatementsPanel } from "@/components/Financials";
import { Empty, Notice, PageHeader, SampleBadge, Tabs } from "@/components/ui";
import type { Company } from "@/lib/types";

export default function AnalysisPage() {
  const [c, setC] = useState<Company | null>(null);
  const [cons, setCons] = useState("consolidated");
  const [tab, setTab] = useState<"ratios" | "statements">("ratios");
  return (
    <>
      <PageHeader title="Financial analysis" subtitle="Statements and ratios, each with its formula and inputs."
        actions={<><CompanyPicker value={c} onChange={setC} /><ConsolidationToggle value={cons} onChange={setCons} /></>} />
      {!c ? <Empty>Select a company to analyse its statements and ratios.</Empty> : (
        <>
          <div className="mb-3 flex items-center gap-2 text-ink-2">
            <Link href={`/companies/${c.id}`} className="font-medium text-ink hover:text-accent">{c.name}</Link>
            <SampleBadge show={c.is_sample} /><span className="num text-ink-3">{c.nse_symbol} · {c.industry_group}</span>
          </div>
          {c.statement_model !== "industrial" && <div className="mb-3"><Notice tone="warn">This company uses the {c.statement_model} statement model; industrial ratios are marked not applicable.</Notice></div>}
          <Tabs value={tab} onChange={setTab} tabs={[{ id: "ratios", label: "Ratio analysis" }, { id: "statements", label: "Statements & provenance" }]} />
          {tab === "ratios" ? <RatioPanel key={c.id + cons} companyId={c.id} consolidation={cons} />
            : <StatementsPanel key={c.id + cons} companyId={c.id} consolidation={cons} />}
        </>
      )}
    </>
  );
}
