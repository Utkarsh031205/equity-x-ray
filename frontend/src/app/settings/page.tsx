"use client";

import { Download, Upload } from "lucide-react";
import { useState } from "react";
import { BarSeries } from "@/components/charts";
import { Badge, Button, Card, ErrorBox, KV, Loading, Notice, PageHeader, Stat, StatRow, inputCls } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { fmtDateTime, fmtNum } from "@/lib/format";

type Usage = {
  model: string; embedding_model: string; configured: boolean;
  limits: Record<string, number>;
  today: { generate_requests: number; embed_requests: number; resets_at: string };
  by_day: Record<string, { requests: number; input_tokens: number; output_tokens: number; errors: number }>;
  by_agent: Record<string, { requests: number; input_tokens: number; output_tokens: number; errors: number }>;
  recent: { id: number; created_at: string; model: string; kind: string; agent: string | null; investigation_id: string | null; attempt: number;
    status: string; input_tokens: number | null; output_tokens: number | null; latency_ms: number | null; error_type: string | null; error_message: string | null }[];
};
type Settings = {
  gemini_configured: boolean; model: string; embedding_model: string; embedding_dim: number; thinking_budget: number | null; temperature: number;
  limits: Record<string, number>; agents: Record<string, string | number>; uploads: Record<string, number>; ocr_available: boolean; auth_enabled: boolean;
};

function ImportCard() {
  const [file, setFile] = useState<File | null>(null);
  const [kind, setKind] = useState<"financials" | "xbrl">("financials");
  const [source, setSource] = useState("");
  const [res, setRes] = useState<unknown>(null);
  const [err, setErr] = useState<Error | null>(null);
  const run = async () => {
    if (!file) return;
    setErr(null); setRes(null);
    const fd = new FormData();
    fd.append("file", file);
    if (kind === "financials") fd.append("source_name", source || file.name);
    try { setRes(await api(`/imports/${kind}`, { method: "POST", body: fd })); } catch (e) { setErr(e as Error); }
  };
  return (
    <Card title="Data import" subtitle="Load real filings. Imported data is never flagged as sample.">
      <div className="space-y-2">
        <div className="flex gap-2">
          {(["financials", "xbrl"] as const).map((k) => <Button key={k} size="sm" variant={kind === k ? "primary" : "secondary"} onClick={() => setKind(k)}>{k === "financials" ? "CSV / JSON" : "XBRL"}</Button>)}
          <a href="/api/imports/template.csv" className="ml-auto"><Button size="sm" variant="ghost"><Download size={12} />CSV template</Button></a>
        </div>
        <input type="file" accept={kind === "xbrl" ? ".xml,.xbrl" : ".csv,.json"} onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          className="block w-full text-[12px] text-ink-2 file:mr-3 file:rounded-md file:border-0 file:bg-white/[0.06] file:px-3 file:py-1.5 file:text-ink" />
        {kind === "financials" && <input className={inputCls} placeholder="Source name (e.g. Annual Report FY2025, company IR site)" value={source} onChange={(e) => setSource(e.target.value)} />}
        <Button variant="primary" onClick={run} disabled={!file}><Upload size={13} />Import</Button>
        <div className="text-[11.5px] text-ink-3">Units are normalised to INR crore (rupees, thousand, lakh, million, billion). Blank cells are stored as missing, never zero. The whole file is rejected if any row is invalid. XBRL element mapping targets the Ind AS results taxonomy — verify against your filings; unmapped elements are listed.</div>
        <ErrorBox error={err} />
        {err && (err as { detail?: { errors?: string[] } }).detail?.errors && <ul className="list-disc pl-4 text-[11.5px] text-critical">{(err as unknown as { detail: { errors: string[] } }).detail.errors.slice(0, 10).map((e) => <li key={e}>{e}</li>)}</ul>}
        {res != null && <pre className="max-h-56 overflow-auto rounded-lg border border-line bg-bg p-3 text-[11.5px] text-ink-2">{JSON.stringify(res, null, 1)}</pre>}
      </div>
    </Card>
  );
}

export default function SettingsPage() {
  const { data: u, error, loading } = useApi<Usage>("/usage", { poll: 15000 });
  const { data: s } = useApi<Settings>("/settings");
  const days = u ? Object.entries(u.by_day).map(([d, v]) => ({ d: d.slice(5), requests: v.requests, tokens: v.input_tokens + v.output_tokens })) : [];
  return (
    <>
      <PageHeader title="Settings & API usage" subtitle="Model, quota and token usage." />
      {loading && <Loading />}
      <ErrorBox error={error} />
      {s && !s.gemini_configured && <div className="mb-3"><Notice tone="warn">GEMINI_API_KEY is not set. Add it to <code>.env</code> (see <code>.env.example</code>) and restart the backend. Deterministic analytics work without it.</Notice></div>}
      {u && s && (
        <div className="space-y-4">
          <StatRow cols={4}>
            <Stat label="Generate requests today" value={`${u.today.generate_requests} / ${u.limits.daily_request_budget}`} sub={`resets ${fmtDateTime(u.today.resets_at)} (Pacific day)`} />
            <Stat label="Embedding requests today" value={`${u.today.embed_requests} / ${u.limits.embedding_daily_request_budget}`} />
            <Stat label="Tokens (14 days)" value={fmtNum(Object.values(u.by_day).reduce((a, v) => a + v.input_tokens + v.output_tokens, 0), 0)} />
            <Stat label="Errors (14 days)" value={Object.values(u.by_day).reduce((a, v) => a + v.errors, 0)} sub="429 / timeout / budget / invalid output" />
          </StatRow>
          <div className="grid gap-4 xl:grid-cols-[1.2fr_1fr]">
            <Card title="Daily requests (last 14 days)">
              {days.length ? <BarSeries data={days} xKey="d" yKey="requests" label="Requests" height={180} /> : <div className="py-6 text-ink-3">No API usage recorded yet.</div>}
            </Card>
            <Card title="Usage by agent" pad={false}>
              <table className="dt"><thead><tr><th>Agent</th><th className="r">Requests</th><th className="r">Input tok.</th><th className="r">Output tok.</th><th className="r">Errors</th></tr></thead>
                <tbody>{Object.entries(u.by_agent).map(([a, v]) => (
                  <tr key={a}><td>{a}</td><td className="r num">{v.requests}</td><td className="r num">{fmtNum(v.input_tokens, 0)}</td><td className="r num">{fmtNum(v.output_tokens, 0)}</td><td className="r num">{v.errors}</td></tr>))}
                  {!Object.keys(u.by_agent).length && <tr><td colSpan={5} className="py-4 text-center text-ink-3">—</td></tr>}
                </tbody></table>
            </Card>
          </div>
          <div className="grid gap-4 xl:grid-cols-3">
            <Card title="Model configuration">
              <KV k="Gemini configured" v={s.gemini_configured ? <Badge tone="good">yes</Badge> : <Badge tone="warn">no</Badge>} />
              <KV k="GEMINI_MODEL" v={s.model} mono /><KV k="GEMINI_EMBEDDING_MODEL" v={`${s.embedding_model} (${s.embedding_dim}-d)`} mono />
              <KV k="Temperature" v={s.temperature} mono /><KV k="Thinking budget" v={s.thinking_budget === null || s.thinking_budget < 0 ? "model default" : s.thinking_budget} mono />
              <KV k="Prompt version" v={String(s.agents.prompt_version)} mono />
              <KV k="OCR (PaddleOCR)" v={s.ocr_available ? "installed" : "not installed"} />
              <KV k="API auth" v={s.auth_enabled ? "token required" : "disabled (local)"} />
            </Card>
            <Card title="Quota controls" subtitle="Set from your AI Studio quota page">
              {Object.entries(s.limits).map(([k, v]) => <KV key={k} k={k.replace(/_/g, " ")} v={v} mono />)}
              <KV k="agent max iterations" v={String(s.agents.max_iterations)} mono />
              <KV k="assistant max iterations" v={String(s.agents.assistant_max_iterations)} mono />
            </Card>
            <ImportCard />
          </div>
          <Card title="Recent API requests" pad={false}>
            <div className="max-h-[420px] overflow-auto">
              <table className="dt"><thead><tr><th>Time</th><th>Kind</th><th>Agent</th><th>Model</th><th>Status</th><th className="r">Attempt</th><th className="r">In</th><th className="r">Out</th><th className="r">Latency</th><th>Error</th></tr></thead>
                <tbody>{u.recent.map((r) => (
                  <tr key={r.id}><td className="num whitespace-nowrap text-ink-3">{fmtDateTime(r.created_at)}</td><td>{r.kind}</td><td>{r.agent}</td><td className="num text-ink-3">{r.model}</td>
                    <td><Badge tone={r.status === "success" ? "good" : "bad"}>{r.status}</Badge></td><td className="r num">{r.attempt}</td>
                    <td className="r num">{r.input_tokens ?? "—"}</td><td className="r num">{r.output_tokens ?? "—"}</td><td className="r num">{r.latency_ms ? `${r.latency_ms} ms` : "—"}</td>
                    <td className="max-w-[260px] truncate text-[11.5px] text-ink-3" title={r.error_message ?? ""}>{r.error_type}</td></tr>))}
                  {!u.recent.length && <tr><td colSpan={10} className="py-4 text-center text-ink-3">No requests yet.</td></tr>}
                </tbody></table>
            </div>
          </Card>
        </div>
      )}
    </>
  );
}
