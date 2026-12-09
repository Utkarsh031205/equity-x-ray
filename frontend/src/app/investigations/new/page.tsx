"use client";

import { Microscope } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { CompanyPicker } from "@/components/CompanyPicker";
import { Button, Card, ErrorBox, Notice, PageHeader, SampleBadge, cx, inputCls } from "@/components/ui";
import { api, post, useApi } from "@/lib/api";
import type { Company } from "@/lib/types";

const DESCRIPTIONS: Record<string, string> = {
  full: "All five specialists: financial, forensic, governance, documents and peers, then a synthesis.",
  financial_health: "Trends in growth, margins, returns, leverage and cash generation, with forensic and peer context.",
  forensic: "Accounting red flags — cash conversion, receivables, inventory, debt, exceptional items — plus annual-report evidence.",
  governance: "Promoters, pledges, auditors, directors, related parties, litigation and regulatory actions.",
  documents: "Annual report review: auditor observations, contingent liabilities, management commentary.",
  peer: "Relative strengths and weaknesses against industry peers on a common fiscal year.",
};

export default function NewInvestigationPage() {
  const router = useRouter();
  const [company, setCompany] = useState<Company | null>(null);
  const [type, setType] = useState("full");
  const [question, setQuestion] = useState("");
  const [cons, setCons] = useState("consolidated");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const { data: types } = useApi<{ types: { code: string; label: string }[] }>("/investigations/types");
  const { data: detail } = useApi<Company>(company ? `/companies/${company.id}` : null);
  const bases = detail?.consolidations?.length ? detail.consolidations : ["consolidated"];
  const basis = bases.includes(cons) ? cons : bases[0];
  const { data: settings } = useApi<{ gemini_configured: boolean; model: string; limits: { daily_request_budget: number } }>("/settings");

  useEffect(() => {
    const cid = new URLSearchParams(window.location.search).get("company");
    if (cid) api<Company>(`/companies/${cid}`).then(setCompany).catch(() => {});
  }, []);

  const start = async () => {
    if (!company) return;
    setBusy(true); setErr(null);
    try {
      const r = await post<{ id: string }>("/investigations", { company_id: company.id, investigation_type: type, question: question || null, consolidation: basis });
      router.push(`/investigations/${r.id}`);
    } catch (e) { setErr(e as Error); setBusy(false); }
  };

  return (
    <>
      <PageHeader crumbs={[{ href: "/investigations", label: "Investigations" }]} title="New investigation"
        subtitle="Specialist agents gather evidence and produce a cited report." />
      <div className="grid max-w-[1100px] gap-4 lg:grid-cols-[1fr_320px]">
        <Card>
          <div className="space-y-4">
            <div>
              <div className="mb-1 text-[12px] font-medium text-ink-2">1. Company</div>
              <CompanyPicker value={company} onChange={setCompany} className="w-full" />
              {company && <div className="mt-1.5 flex items-center gap-2 text-[12px] text-ink-3">{company.nse_symbol} · {company.industry_group} · latest FY{company.latest_fiscal_year}<SampleBadge show={company.is_sample} /></div>}
            </div>
            <div>
              <div className="mb-1 text-[12px] font-medium text-ink-2">2. Investigation type</div>
              <div className="grid gap-2 md:grid-cols-2">
                {(types?.types ?? []).map((t) => (
                  <button key={t.code} onClick={() => setType(t.code)}
                    className={cx("rounded-lg border px-3.5 py-3 text-left transition-colors", type === t.code ? "border-accent/60 bg-accent/[0.08]" : "border-line hover:bg-elevated/60")}>
                    <div className="text-[12.5px] font-medium text-ink">{t.label}</div>
                    <div className="mt-0.5 text-[11.5px] text-ink-3">{DESCRIPTIONS[t.code]}</div>
                  </button>))}
              </div>
            </div>
            <div>
              <div className="mb-1 text-[12px] font-medium text-ink-2">3. Research question <span className="text-ink-3">(optional)</span></div>
              <textarea className={inputCls + " h-20 py-2"} value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={2000}
                placeholder="e.g. Why did operating cash flow decline while profits rose?" />
            </div>
            <div className="flex items-center gap-3">
              <div className="text-[12px] font-medium text-ink-2">Statements basis</div>
              {bases.map((c) => (
                <label key={c} className="flex items-center gap-1.5 text-[12.5px] text-ink-2"><input type="radio" checked={basis === c} onChange={() => setCons(c)} />{c}</label>))}
              {bases.length === 1 && <span className="text-[11.5px] text-ink-3">(only basis available for this company)</span>}
            </div>
            <ErrorBox error={err} />
            <Button variant="primary" onClick={start} disabled={!company || busy}><Microscope size={14} />{busy ? "Starting…" : "Start investigation"}</Button>
          </div>
        </Card>
        <div className="space-y-3">
          {settings && !settings.gemini_configured && (
            <Notice tone="warn">GEMINI_API_KEY is not set. The investigation will still run every deterministic tool and produce a report, but AI interpretation and synthesis will be replaced by clearly labelled deterministic summaries.</Notice>
          )}
          <Card title="Budget">
            <div className="space-y-1 text-[12px] text-ink-2">
              <p>A full investigation makes roughly 6–9 Gemini requests (plan, one per specialist, two for document search, synthesis).</p>
              <p>Unchanged evidence reuses cached agent outputs — re-running the same question on the same data makes no LLM calls.</p>
              {settings && <p className="num text-ink-3">Model {settings.model} · daily budget {settings.limits.daily_request_budget} requests</p>}
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
