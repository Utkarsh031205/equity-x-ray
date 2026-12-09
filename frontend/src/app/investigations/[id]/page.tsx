"use client";

import {
  Bot, CheckCircle2, ChevronDown, ChevronRight, CircleDashed, Database, Download, FileText, Loader2, MinusCircle,
  RotateCcw, XCircle,
} from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import {
  Badge, BasisBadge, Button, Card, Disclaimer, EmptyState, ErrorBox, LinkButton, Loading, Notice, PageHeader, SampleBadge,
  SeverityBadge, StatusPill, Tabs, cx,
} from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { fmtDateTime, fmtNum, fmtUnit, sevRank, titleCase } from "@/lib/format";

type Evidence = { id: string; kind: string; label: string; data: unknown; source: Record<string, unknown> };
type AFinding = { title: string; severity: string; statement: string; evidence_ids: string[]; basis: string; unsupported?: boolean; evidence?: { id: string; label: string; source: Record<string, unknown> }[] };
type Agent = {
  name: string; title: string; status: string; stage: string | null; llm_status: string | null; cache_hit: boolean; iterations: number;
  tools_called: { tool: string; args: Record<string, unknown>; ok: boolean; at: string }[]; error: string | null;
  started_at: string | null; completed_at: string | null;
  output: ({ summary?: string; findings?: AFinding[]; data_gaps?: string[]; evidence?: Evidence[]; fallback?: boolean } & Record<string, unknown>) | null;
};
type Report = {
  meta: Record<string, string | boolean>; executive_summary: string; synthesis_fallback: boolean;
  key_findings: AFinding[]; further_investigation: string[]; limitations: string[];
  scope: { steps: { agent: string; objective: string }[]; dropped_for_missing_data: string[]; rationale: string; restated_question: string };
  auditor_observations: { document: string; document_id: number; page: number; type: string; opinion: string | null; excerpt: string }[];
  red_flags: { id: number; title: string; severity: string; fiscal_year: number; category: string; value: number | null; unit: string | null }[];
};
type Inv = {
  id: string; status: string; error: string | null; type: string; type_label: string; question: string | null; consolidation: string;
  model: string; prompt_version: string; created_at: string; started_at: string | null; completed_at: string | null;
  company: { id: number; name: string; symbol: string; is_sample: boolean };
  plan: (Report["scope"] & { data_availability?: Record<string, number> }) | null;
  usage: { llm_calls: number; input_tokens: number; output_tokens: number };
  agents: Agent[]; report: Report | null;
};

/* The seven analysis stages, each bound to the agent row the backend actually updates. */
const STAGES = [
  { agent: "orchestrator", label: "Financial data collection", desc: "Checks available statements, documents and disclosures; plans the investigation." },
  { agent: "financial_analysis", label: "Financial statement analysis", desc: "Trends in growth, margins, returns, leverage and cash." },
  { agent: "forensic_investigation", label: "Anomaly detection", desc: "Interprets rule, statistical, ML and peer red flags." },
  { agent: "governance", label: "Governance analysis", desc: "Promoters, auditors, board changes, related parties." },
  { agent: "peer_analysis", label: "Peer comparison", desc: "Relative position on a common reporting period." },
  { agent: "document_intelligence", label: "Document intelligence", desc: "Auditor observations and passages with page citations." },
  { agent: "synthesis", label: "Final synthesis", desc: "Consolidates module findings into the report." },
];

const LLM_LABEL: Record<string, [string, "good" | "accent" | "warn" | "bad" | "neutral"]> = {
  ok: ["Gemini", "good"], cached: ["Cached", "accent"], not_needed: ["No LLM needed", "neutral"], not_configured: ["LLM not configured", "warn"],
  budget_exceeded: ["Budget reached", "bad"], quota_exhausted: ["Quota exhausted", "bad"], rate_limited: ["Rate limited", "bad"],
  timeout: ["Timeout", "bad"], error: ["LLM error", "bad"], model_unavailable: ["Model unavailable", "bad"],
};

function duration(a: string | null, b: string | null) {
  if (!a) return "";
  const ms = (b ? new Date(b) : new Date()).getTime() - new Date(a).getTime();
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

function StageIcon({ s }: { s: string }) {
  if (s === "completed") return <CheckCircle2 size={17} className="text-positive" />;
  if (s === "running") return <Loader2 size={17} className="animate-spin text-accent" />;
  if (s === "failed") return <XCircle size={17} className="text-critical" />;
  if (s === "skipped" || s === "not_planned") return <MinusCircle size={17} className="text-ink-3" />;
  return <CircleDashed size={17} className="text-ink-3" />;
}

function EvidenceLine({ e }: { e: Evidence }) {
  const src = e.source ?? {};
  const data = e.data;
  return (
    <div className="rounded-lg border border-line-soft bg-bg/50 px-3 py-2 text-[12.5px]">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
        <span className="num text-ink-3">{e.id}</span>
        <span className="text-ink">{e.label}</span>
        {src.document_id ? <Link className="inline-flex items-center gap-1 text-accent hover:underline" href={`/documents/${src.document_id}?page=${src.page}`}><FileText size={11} />{String(src.document)} · p.{String(src.page)}</Link> : null}
        {src.red_flag_id ? <span className="text-ink-3">red flag #{String(src.red_flag_id)}</span> : null}
        {src.table && !src.red_flag_id ? <span className="num text-ink-3">{String(src.table)}{src.ratio ? `.${src.ratio}` : src.metric ? `.${src.metric}` : ""}</span> : null}
        {src.source_reference ? <span className="text-ink-3">{String(src.source_reference)}</span> : null}
      </div>
      {data !== undefined && data !== null && (
        <div className="num mt-1 line-clamp-3 break-words text-[11.5px] text-ink-3">{typeof data === "string" ? data : JSON.stringify(data)}</div>)}
    </div>
  );
}

function FindingCard({ f, evidence, module }: { f: AFinding; evidence: Record<string, Evidence>; module?: string }) {
  const [open, setOpen] = useState(false);
  const refs = f.evidence_ids.map((id) => evidence[id]).filter(Boolean);
  return (
    <div className="border-b border-line-soft px-[18px] py-3.5 last:border-0">
      <div className="flex flex-wrap items-center gap-2.5">
        <SeverityBadge severity={f.severity} /><span className="text-[14px] font-medium text-ink">{f.title}</span>
        <BasisBadge basis={f.basis} />
        {f.unsupported && <Badge tone="warn" title="The model claimed support that could not be matched to evidence">unsupported claim</Badge>}
        {module && <span className="ml-auto text-[12px] text-ink-3">{module}</span>}
      </div>
      <p className="mt-1.5 text-[13.5px] leading-relaxed text-ink-2">{f.statement}</p>
      {refs.length > 0 && (
        <button onClick={() => setOpen(!open)} aria-expanded={open} className="mt-2 inline-flex items-center gap-1 text-[12.5px] text-accent hover:underline">
          {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}{refs.length} supporting evidence item{refs.length > 1 ? "s" : ""}
        </button>)}
      {open && <div className="mt-2 space-y-1.5">{refs.map((r) => <EvidenceLine key={r.id} e={r} />)}</div>}
    </div>
  );
}

function Stepper({ inv, selected, onSelect }: { inv: Inv; selected: string | null; onSelect: (a: string) => void }) {
  const byName = Object.fromEntries(inv.agents.map((a) => [a.name, a]));
  const av = inv.plan?.data_availability ?? {};
  const NEEDS: Record<string, string> = { governance: "governance_records", document_intelligence: "documents", peer_analysis: "peers" };
  const noData = (agent: string) => NEEDS[agent] !== undefined && av[NEEDS[agent]] === 0;
  const dropped = new Set([...(inv.plan?.dropped_for_missing_data ?? []), ...STAGES.map((s) => s.agent).filter(noData)]);
  return (
    <ol className="space-y-1">
      {STAGES.map((st, i) => {
        const a = byName[st.agent];
        const status = a ? a.status : dropped.has(st.agent) || inv.plan ? "not_planned" : "pending";
        const [lbl, tone] = LLM_LABEL[a?.llm_status ?? ""] ?? [null, "neutral"];
        const clickable = !!a?.output;
        return (
          <li key={st.agent}>
            <button disabled={!clickable} onClick={() => onSelect(st.agent)} aria-current={selected === st.agent}
              className={cx("relative flex w-full gap-3 rounded-lg px-3 py-2.5 text-left transition-colors",
                selected === st.agent ? "bg-elevated" : clickable ? "hover:bg-elevated/60" : "cursor-default",
                status === "running" && "bg-accent/[0.06]")}>
              <div className="flex flex-col items-center">
                <StageIcon s={status} />
                {i < STAGES.length - 1 && <span className="mt-1 w-px flex-1 bg-line" />}
              </div>
              <div className="min-w-0 flex-1 pb-1">
                <div className="flex items-center gap-2">
                  <span className="num text-[11.5px] text-ink-3">{i + 1}</span>
                  <span className={cx("text-[13.5px]", status === "not_planned" ? "text-ink-3" : "text-ink")}>{st.label}</span>
                </div>
                <div className="mt-0.5 text-[12px] text-ink-3">
                  {status === "not_planned" ? (dropped.has(st.agent) ? "Not run — no data available" : "Not part of this plan")
                    : a?.status === "pending" ? st.desc : a?.stage ?? st.desc}
                </div>
                {a && a.status !== "pending" && (
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11.5px] text-ink-3">
                    {lbl && <Badge tone={tone}>{lbl}</Badge>}
                    {a.cache_hit && <Badge tone="accent"><Database size={10} />cached</Badge>}
                    {a.tools_called?.length > 0 && <span>{a.tools_called.length} tool calls</span>}
                    {a.started_at && <span className="num">· {duration(a.started_at, a.completed_at)}</span>}
                  </div>
                )}
                {a?.error && <div className="mt-1 text-[12px] text-critical">{a.error}</div>}
              </div>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

function ModuleView({ agent, evidence }: { agent: Agent; evidence: Record<string, Evidence> }) {
  const o = agent.output ?? {};
  const ev = o.evidence ?? [];
  const kinds = ev.reduce<Record<string, number>>((m, e) => ({ ...m, [e.kind]: (m[e.kind] ?? 0) + 1 }), {});
  return (
    <div className="space-y-6">
      <Card title={agent.title} subtitle={o.fallback ? "Deterministic summary — LLM interpretation unavailable" : "AI interpretation of the evidence below"}
        actions={o.fallback ? <Badge tone="warn">Fallback</Badge> : <BasisBadge basis="interpretation" />}>
        <p className="text-[13.5px] leading-relaxed text-ink">{o.summary ?? "—"}</p>
        {(o.data_gaps ?? []).length > 0 && <div className="mt-3 text-[12.5px] text-ink-3">Data gaps: {o.data_gaps!.join("; ")}</div>}
      </Card>
      <Card title="Findings" pad={false}>
        {(o.findings ?? []).length ? (o.findings ?? []).map((f, i) => <FindingCard key={i} f={f} evidence={evidence} />)
          : <div className="px-[18px] py-6 text-[13px] text-ink-3">This module reported no findings.</div>}
      </Card>
      <div className="grid gap-6 xl:grid-cols-[1fr_1.4fr]">
        <Card title="Sources examined" subtitle="Approved tools this module called">
          {agent.tools_called.length ? (
            <ul className="space-y-2 text-[12.5px]">{agent.tools_called.map((t, i) => (
              <li key={i} className="flex items-start gap-2"><span className={cx("mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full", t.ok ? "bg-positive" : "bg-critical")} />
                <div><span className="num text-ink">{t.tool}</span>
                  <div className="num break-all text-[11.5px] text-ink-3">{JSON.stringify(t.args)}</div></div></li>))}
            </ul>) : <div className="text-[13px] text-ink-3">No tools called.</div>}
        </Card>
        <Card title={`Evidence collected (${ev.length})`} subtitle={Object.entries(kinds).map(([k, n]) => `${n} ${titleCase(k).toLowerCase()}`).join(" · ")}>
          <div className="max-h-[420px] space-y-1.5 overflow-y-auto">{ev.map((e) => <EvidenceLine key={e.id} e={e} />)}</div>
        </Card>
      </div>
    </div>
  );
}

function ReportView({ inv, r, evidence }: { inv: Inv; r: Report; evidence: Record<string, Evidence> }) {
  return (
    <div className="grid gap-6 2xl:grid-cols-[1.6fr_1fr]">
      <div className="space-y-6">
        <Card title="Executive summary" subtitle={r.synthesis_fallback ? "Deterministic summary — language model unavailable" : "AI interpretation of cited evidence"}
          actions={r.synthesis_fallback ? <Badge tone="warn">Deterministic</Badge> : <BasisBadge basis="interpretation" />}>
          <div className="whitespace-pre-wrap text-[14px] leading-[1.7] text-ink">{r.executive_summary}</div>
        </Card>
        <Card title="Key findings" subtitle="Each finding shows its basis and links to supporting evidence" pad={false}>
          {r.key_findings.length ? [...r.key_findings].sort((a, b) => sevRank(b.severity) - sevRank(a.severity))
            .map((f, i) => <FindingCard key={i} f={f} evidence={evidence} />) : <div className="px-[18px] py-6 text-[13px] text-ink-3">No key findings.</div>}
        </Card>
        {r.further_investigation?.length > 0 && (
          <Card title="Recommended further investigation"><ul className="list-disc space-y-1.5 pl-5 text-[13.5px] text-ink-2">{r.further_investigation.map((x) => <li key={x}>{x}</li>)}</ul></Card>)}
        <Card title="Auditor observations" pad={false}>
          {r.auditor_observations.length ? r.auditor_observations.map((o, i) => (
            <div key={i} className="border-b border-line-soft px-[18px] py-3 last:border-0">
              <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
                <Badge tone={o.opinion && o.opinion !== "unmodified" ? "bad" : "neutral"}>{titleCase(o.type)}{o.opinion ? `: ${o.opinion}` : ""}</Badge>
                <Link className="inline-flex items-center gap-1 text-accent hover:underline" href={`/documents/${o.document_id}?page=${o.page}`}><FileText size={11} />{o.document} · p.{o.page}</Link>
              </div>
              <div className="mt-1.5 text-[12.5px] text-ink-3">{o.excerpt}</div>
            </div>)) : <div className="px-[18px] py-6 text-[13px] text-ink-3">No processed auditor’s report for this company.</div>}
        </Card>
      </div>
      <div className="space-y-6">
        <Card title="Scope">
          <div className="space-y-2.5 text-[13px] text-ink-2">
            {r.scope.restated_question && <p><span className="text-ink-3">Question · </span>{r.scope.restated_question}</p>}
            <p><span className="text-ink-3">Plan rationale · </span>{r.scope.rationale}</p>
            {inv.plan?.data_availability && (
              <div className="flex flex-wrap gap-1.5">{Object.entries(inv.plan.data_availability).map(([k, v]) => <Badge key={k}>{titleCase(k)}: {v}</Badge>)}</div>)}
          </div>
        </Card>
        <Card title="Red flags in scope" pad={false}>
          {r.red_flags.slice(0, 12).map((f) => (
            <div key={f.id} className="flex items-start gap-3 border-b border-line-soft px-[18px] py-2.5 last:border-0">
              <div className="w-[82px] shrink-0"><SeverityBadge severity={f.severity} /></div>
              <span className="flex-1 text-[13px] text-ink-2">{f.title}</span>
              <span className="num text-[12.5px] text-ink-3">{f.value !== null ? fmtUnit(f.value, f.unit) : ""}</span>
            </div>))}
          {!r.red_flags.length && <div className="px-[18px] py-6 text-[13px] text-ink-3">None.</div>}
        </Card>
        <Card title="Limitations and missing data">
          <ul className="list-disc space-y-1.5 pl-5 text-[13px] text-ink-2">{r.limitations.map((x) => <li key={x}>{x}</li>)}</ul>
        </Card>
      </div>
    </div>
  );
}

function InvestigationInner() {
  const { id } = useParams<{ id: string }>();
  const { data: inv, error, loading, reload } = useApi<Inv>(`/investigations/${id}`, {
    poll: (d) => (d && (d.status === "queued" || d.status === "running") ? 1500 : false),
  });
  const [tab, setTab] = useState<"report" | "modules" | "evidence">("report");
  const [stage, setStage] = useState<string | null>(null);
  const [resumeErr, setResumeErr] = useState<Error | null>(null);
  const evidence = useMemo(() => {
    const m: Record<string, Evidence> = {};
    inv?.agents.forEach((a) => (a.output?.evidence ?? []).forEach((e) => (m[e.id] = e)));
    return m;
  }, [inv]);
  if (loading) return <Loading rows={10} />;
  if (error || !inv) return <ErrorBox error={error ?? new Error("Investigation not found")} />;

  const active = inv.status === "queued" || inv.status === "running";
  const planned = inv.agents.length;
  const finished = inv.agents.filter((a) => ["completed", "skipped", "failed"].includes(a.status)).length;
  const modules = inv.agents.filter((a) => a.output && a.name !== "orchestrator" && a.name !== "synthesis");
  const selectedAgent = inv.agents.find((a) => a.name === (stage ?? modules[0]?.name));
  const docs = Object.values(evidence).filter((e) => e.source?.document_id);
  const resume = async () => {
    setResumeErr(null);
    try { await api(`/investigations/${id}/resume`, { method: "POST" }); reload(); } catch (e) { setResumeErr(e as Error); }
  };

  return (
    <>
      <PageHeader crumbs={[{ href: "/investigations", label: "Investigations" }]}
        title={<>{inv.company.name}<SampleBadge show={inv.company.is_sample} /><StatusPill status={inv.status} /></>}
        subtitle={inv.question ? `“${inv.question}”` : "Full investigation — no specific question"}
        meta={<>
          <Link href={`/companies/${inv.company.id}`} className="num rounded-md bg-elevated px-1.5 py-0.5 text-[12px] text-ink hover:text-accent">{inv.company.symbol}</Link>
          <span>{inv.type_label}</span><span>{titleCase(inv.consolidation)} statements</span>
          <span>Started {fmtDateTime(inv.started_at ?? inv.created_at)}</span>
          <span className="num">{inv.model} · prompts {inv.prompt_version}</span>
        </>}
        actions={<>
          {(inv.status === "interrupted" || inv.status === "failed") && <Button onClick={resume}><RotateCcw size={14} />Resume from checkpoint</Button>}
          <LinkButton variant="secondary" href={`/assistant?investigation=${inv.id}`}><Bot size={14} />Ask about this</LinkButton>
          {inv.report && <a href={`/api/investigations/${id}/report.pdf`} className="inline-flex h-[34px] items-center gap-1.5 rounded-lg bg-accent px-3.5 text-[13px] font-medium text-white hover:bg-[#5a9cf7]"><Download size={14} />Export PDF</a>}
        </>} />
      <ErrorBox error={resumeErr} />
      {inv.error && <div className="mb-5"><Notice tone="warn">{inv.error}</Notice></div>}

      <div className="grid gap-6 lg:grid-cols-[320px_1fr]">
        <aside className="space-y-4 lg:sticky lg:top-6 lg:self-start">
          <Card pad={false}>
            <div className="border-b border-line-soft px-4 py-3.5">
              <div className="flex items-baseline justify-between text-[12.5px]">
                <span className="text-ink-2">Analysis progress</span>
                <span className="num text-ink">{finished}/{planned} stages</span>
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-elevated" role="progressbar" aria-valuenow={finished} aria-valuemax={planned}>
                <div className={cx("h-full transition-all", inv.status === "failed" ? "bg-critical" : "bg-accent")} style={{ width: `${planned ? (finished / planned) * 100 : 0}%` }} />
              </div>
              <div className="num mt-2.5 grid grid-cols-3 gap-2 text-[11.5px] text-ink-3">
                <div><div className="text-[14px] text-ink">{inv.usage.llm_calls}</div>Gemini calls</div>
                <div><div className="text-[14px] text-ink">{fmtNum(inv.usage.input_tokens, 0)}</div>tokens in</div>
                <div><div className="text-[14px] text-ink">{fmtNum(inv.usage.output_tokens, 0)}</div>tokens out</div>
              </div>
            </div>
            <div className="p-2"><Stepper inv={inv} selected={tab === "modules" ? selectedAgent?.name ?? null : null}
              onSelect={(a) => { setStage(a); setTab("modules"); }} /></div>
          </Card>
          <p className="px-1 text-[11.5px] leading-relaxed text-ink-3">
            Stage states come from the backend as each agent runs; nothing here is simulated. Click a completed stage to inspect its findings and evidence.
          </p>
        </aside>

        <div className="min-w-0">
          {active && !inv.report && (
            <div className="mb-6"><Notice>Investigation in progress. Module findings appear here as each stage completes.</Notice></div>)}
          <Tabs value={tab} onChange={setTab} tabs={[
            { id: "report", label: "Report" },
            { id: "modules", label: `Findings by module (${modules.reduce((n, a) => n + (a.output?.findings?.length ?? 0), 0)})` },
            { id: "evidence", label: `Evidence & sources (${Object.keys(evidence).length})` },
          ]} />
          {tab === "report" && (inv.report ? <ReportView inv={inv} r={inv.report} evidence={evidence} />
            : <EmptyState title="Report not ready yet">The report is generated after the final synthesis stage.</EmptyState>)}
          {tab === "modules" && (selectedAgent?.output ? <ModuleView agent={selectedAgent} evidence={evidence} />
            : <EmptyState title="No module output yet">Module results appear once a stage completes.</EmptyState>)}
          {tab === "evidence" && (
            <div className="space-y-6">
              {docs.length > 0 && (
                <Card title="Documents cited" pad={false}>
                  {Array.from(new Map(docs.map((d) => [`${d.source.document_id}-${d.source.page}`, d])).values()).map((d) => (
                    <Link key={d.id} href={`/documents/${d.source.document_id}?page=${d.source.page}`}
                      className="flex items-center gap-2 border-b border-line-soft px-[18px] py-2.5 text-[13px] text-ink last:border-0 hover:bg-white/[0.015]">
                      <FileText size={13} className="text-ink-3" />{String(d.source.document)}<span className="num text-ink-3">page {String(d.source.page)}</span>
                    </Link>))}
                </Card>)}
              <Card title="All evidence" subtitle="Deterministic tool outputs the agents were given — the only facts they may cite">
                <div className="space-y-1.5">{Object.values(evidence).map((e) => <EvidenceLine key={e.id} e={e} />)}</div>
              </Card>
            </div>
          )}
          <Disclaimer />
        </div>
      </div>
    </>
  );
}

export default function InvestigationPage() {
  return <Suspense fallback={<Loading rows={10} />}><InvestigationInner /></Suspense>;
}
