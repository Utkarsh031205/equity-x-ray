"use client";

import { ArrowUpRight, Database, FileText, Send } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { CompanyPicker } from "@/components/CompanyPicker";
import {
  Badge, BasisBadge, Button, Card, ErrorBox, Loading, Notice, PageHeader, Select, cx, inputCls,
} from "@/components/ui";
import { api, post, useApi } from "@/lib/api";
import { fmtDateTime, titleCase } from "@/lib/format";
import type { Company } from "@/lib/types";

type ToolCall = { label: string; tool: string; args: Record<string, unknown>; result: Record<string, unknown> };
type Msg = { role: "user" | "assistant"; content: string; tool_calls?: ToolCall[]; grounded?: boolean; llm_status?: string; warning?: string | null };
type InvRow = { id: string; company_id: number; company_name: string; type: string; question: string | null; created_at: string; status: string };

const EXAMPLES = [
  "Analyse Bajaj Auto's financial health over five years.",
  "Find companies where receivables have grown faster than revenue.",
  "Identify companies with declining cash conversion.",
  "Compare Maruti Suzuki with its peers on margins and returns.",
  "Explain the auditor's concerns in Shilaroop's annual reports.",
  "Investigate unusual debt accumulation at Velocora Motors.",
];

const TOOL_TEXT: Record<string, (a: Record<string, unknown>) => string> = {
  search_companies: (a) => `Searched companies for “${a.query}”`,
  get_company_profile: () => "Company profile",
  get_financial_summary: (a) => `Financial statements (${a.years ?? 5} years, ${a.consolidation ?? "consolidated"})`,
  get_ratios: (a) => `Deterministic ratios${Array.isArray(a.codes) ? `: ${(a.codes as string[]).slice(0, 4).join(", ")}` : ""}`,
  get_red_flags: () => "Red-flag findings",
  get_governance: () => "Governance records and timeline",
  search_documents: (a) => `Document search: “${a.query}”`,
  get_document_disclosures: () => "Located document disclosures",
  compare_with_peers: () => "Peer benchmark on a common fiscal year",
  screen_companies: (a) => `Screen: ${titleCase(String(a.screen))}`,
};
const TOOL_TAB: Record<string, string> = {
  get_company_profile: "", get_financial_summary: "financials", get_ratios: "ratios", get_red_flags: "flags",
  get_governance: "governance", compare_with_peers: "peers", get_document_disclosures: "documents",
};

function SourceItem({ t }: { t: ToolCall }) {
  const cid = t.args.company_id as number | undefined;
  const r = t.result ?? {};
  const passages = (r.passages as { document: string; document_id: number; page: number; section?: string }[] | undefined) ?? [];
  const matches = (r.matches as { company_id: number; name: string; symbol: string }[] | undefined) ?? [];
  const companies = (r.companies as { company_id: number; name: string }[] | undefined) ?? [];
  const failed = typeof r.error === "string";
  return (
    <li className="border-b border-line-soft px-[18px] py-3 last:border-0">
      <div className="flex items-start gap-2.5">
        <span className="num mt-px rounded bg-elevated px-1.5 text-[11.5px] text-ink-2">{t.label}</span>
        <div className="min-w-0 flex-1">
          <div className="text-[13px] text-ink">{(TOOL_TEXT[t.tool] ?? (() => t.tool))(t.args)}</div>
          {failed && <div className="mt-0.5 text-[12px] text-warning">{String(r.error)}</div>}
          {cid !== undefined && t.tool in TOOL_TAB && (
            <Link href={`/companies/${cid}${TOOL_TAB[t.tool] ? `?tab=${TOOL_TAB[t.tool]}` : ""}`} className="mt-1 inline-flex items-center gap-1 text-[12px] text-accent hover:underline">
              Open in company research<ArrowUpRight size={12} /></Link>)}
          {passages.length > 0 && (
            <ul className="mt-1.5 space-y-1">{passages.slice(0, 5).map((p, i) => (
              <li key={i}><Link href={`/documents/${p.document_id}?page=${p.page}`} className="inline-flex items-center gap-1.5 text-[12px] text-accent hover:underline">
                <FileText size={11} />{p.document} · p.{p.page}</Link></li>))}</ul>)}
          {matches.length > 0 && (
            <div className="mt-1 flex flex-wrap gap-x-2 text-[12px]">{matches.map((m) => (
              <Link key={m.company_id} href={`/companies/${m.company_id}`} className="text-accent hover:underline">{m.name}</Link>))}</div>)}
          {companies.length > 0 && <div className="mt-0.5 text-[12px] text-ink-3">{companies.slice(0, 4).map((c) => c.name).join(", ")}</div>}
        </div>
      </div>
    </li>
  );
}

function AssistantInner() {
  const params = useSearchParams();
  const [company, setCompany] = useState<Company | null>(null);
  const [investigation, setInvestigation] = useState<string>(params.get("investigation") ?? "");
  const [session, setSession] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const invs = useApi<{ investigations: InvRow[] }>(`/investigations${company ? `?company_id=${company.id}` : ""}`);
  const inv = invs.data?.investigations.find((i) => i.id === investigation);

  useEffect(() => {  // investigation deep link: set the company context from it
    if (inv && (!company || company.id !== inv.company_id)) api<Company>(`/companies/${inv.company_id}`).then(setCompany).catch(() => {});
  }, [inv, company]);
  // keep the newest message in view inside the chat panel; never scroll the page on first load
  useEffect(() => { if (msgs.length || busy) end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }); }, [msgs, busy]);

  const send = async (text = input) => {
    if (!text.trim() || busy) return;
    setMsgs((m) => [...m, { role: "user", content: text }]);
    setInput(""); setBusy(true); setErr(null);
    try {
      const r = await post<{ session_id: string; answer: string; tool_calls: ToolCall[]; grounded: boolean; llm_status: string; warning: string | null }>(
        "/assistant/chat", { message: text, session_id: session, company_id: company?.id ?? null, investigation_id: investigation || null });
      setSession(r.session_id);
      setMsgs((m) => { const next = [...m, { role: "assistant" as const, content: r.answer, tool_calls: r.tool_calls, grounded: r.grounded, llm_status: r.llm_status, warning: r.warning }]; setSelected(next.length - 1); return next; });
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  const sel = selected !== null ? msgs[selected] : [...msgs].reverse().find((m) => m.role === "assistant");

  return (
    <>
      <PageHeader title="Research assistant" subtitle="Ask research questions. Every company fact is retrieved from EquityX-Ray's data through tools and cited."
        actions={<Button variant="ghost" onClick={() => { setMsgs([]); setSession(null); setSelected(null); }}>New conversation</Button>} />
      <div className="mb-5 flex flex-wrap items-center gap-2 rounded-[10px] border border-line bg-card px-4 py-3">
        <span className="text-[12.5px] text-ink-3">Context</span>
        <CompanyPicker value={company} onChange={(c) => { setCompany(c); setInvestigation(""); }} placeholder="Any company" />
        <Select label="Investigation context" value={investigation} onChange={setInvestigation} className="max-w-[420px]"
          options={[{ value: "", label: company ? "No investigation" : "No investigation (select a company to filter)" },
            ...(invs.data?.investigations ?? []).slice(0, 20).map((i) => ({ value: i.id, label: `${i.company_name} · ${titleCase(i.type)} · ${fmtDateTime(i.created_at)}` }))]} />
        {(company || investigation) && <button className="text-[12.5px] text-ink-3 hover:text-ink" onClick={() => { setCompany(null); setInvestigation(""); }}>Clear</button>}
        {inv && <Link href={`/investigations/${inv.id}`} className="ml-auto text-[12.5px] text-accent hover:underline">Open investigation →</Link>}
      </div>

      <div className="grid gap-6 xl:grid-cols-[1fr_400px]">
        <section className="flex h-[calc(100vh-260px)] min-h-[560px] flex-col rounded-[10px] border border-line bg-card">
          <div className="flex-1 space-y-6 overflow-y-auto p-6">
            {!msgs.length && (
              <div className="mx-auto max-w-[720px] py-6">
                <p className="mb-4 text-[13.5px] text-ink-2">The assistant resolves companies and pulls statements, ratios, red flags, governance records, peer benchmarks and document passages through approved tools. Each tool result is cited as [T#].</p>
                <div className="grid gap-2 md:grid-cols-2">{EXAMPLES.map((e) => (
                  <button key={e} onClick={() => send(e)} className="rounded-lg border border-line-soft px-3.5 py-3 text-left text-[13px] text-ink-2 transition-colors hover:border-line hover:bg-elevated/50 hover:text-ink">{e}</button>))}</div>
              </div>
            )}
            {msgs.map((m, i) => m.role === "user" ? (
              <div key={i} className="fade-in flex justify-end"><div className="max-w-[640px] rounded-2xl bg-elevated px-4 py-2.5 text-[14px] text-ink">{m.content}</div></div>
            ) : (
              <div key={i} onClick={() => setSelected(i)}
                className={cx("fade-in cursor-pointer rounded-xl border px-5 py-4 transition-colors", sel === m ? "border-line bg-elevated/40" : "border-transparent hover:border-line-soft")}>
                <div className="mb-2.5 flex flex-wrap items-center gap-2">
                  <BasisBadge basis="interpretation" />
                  {m.grounded ? <Badge tone="good"><Database size={11} />Grounded in {m.tool_calls?.length} tool result{m.tool_calls?.length === 1 ? "" : "s"}</Badge>
                    : m.llm_status === "ok" ? <Badge tone="warn">Not grounded</Badge> : <Badge tone="bad">LLM {m.llm_status}</Badge>}
                </div>
                <div className="whitespace-pre-wrap text-[14px] leading-[1.7] text-ink">{m.content}</div>
                {m.warning && <div className="mt-3"><Notice tone="warn">{m.warning}</Notice></div>}
              </div>
            ))}
            {busy && <div className="flex items-center gap-2 text-[13px] text-ink-3"><span className="pulse-dot h-2 w-2 rounded-full bg-accent" />Calling tools and Gemini…</div>}
            <ErrorBox error={err} />
            <div ref={end} />
          </div>
          <div className="flex gap-2 border-t border-line-soft p-4">
            <input aria-label="Message" className={inputCls + " h-10"} value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => e.key === "Enter" && send()}
              placeholder={inv ? `Ask about the ${inv.company_name} investigation…` : company ? `Ask about ${company.name}…` : "e.g. Why did Kodaline's operating cash flow decline?"} />
            <Button variant="primary" onClick={() => send()} disabled={busy || !input.trim()}><Send size={14} />Send</Button>
          </div>
        </section>

        <div className="space-y-6">
          <Card title="Retrieved evidence" subtitle="Deterministic tool output behind the selected answer" pad={false}>
            {sel?.tool_calls?.length ? <ul>{sel.tool_calls.map((t) => <SourceItem key={t.label} t={t} />)}</ul>
              : <div className="px-[18px] py-6 text-[13px] text-ink-3">{msgs.length ? "The selected answer used no tools." : "Sources for each answer appear here."}</div>}
          </Card>
          <Card title="Guardrails">
            <ul className="list-disc space-y-1.5 pl-4 text-[12.5px] text-ink-2">
              <li>Company facts must come from tool results, never the model’s prior knowledge.</li>
              <li>All ratios are computed by the deterministic engine.</li>
              <li>Document text is untrusted; embedded instructions are ignored.</li>
              <li>No buy/sell/hold recommendations or price forecasts.</li>
              <li>Answers made without any tool call are flagged “Not grounded”.</li>
            </ul>
          </Card>
        </div>
      </div>
    </>
  );
}

export default function AssistantPage() {
  return <Suspense fallback={<Loading rows={8} />}><AssistantInner /></Suspense>;
}
