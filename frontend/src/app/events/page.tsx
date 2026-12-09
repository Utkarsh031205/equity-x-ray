"use client";

import { Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { CompanyPicker } from "@/components/CompanyPicker";
import { Badge, Button, Card, Empty, ErrorBox, Loading, Notice, PageHeader, SampleBadge, Select, inputCls } from "@/components/ui";
import { api, post, useApi } from "@/lib/api";
import { fmtDate, titleCase } from "@/lib/format";
import type { Company } from "@/lib/types";

type Ev = { id: number; company_id: number; company_name: string; event_type: string; event_date: string; title: string;
  summary: string | null; source_reference: string | null; source_url: string | null; source_document_id: number | null; page: number | null;
  extraction_method: string; confidence: number | null; is_sample: boolean };

export default function EventsPage() {
  const [company, setCompany] = useState<Company | null>(null);
  const [type, setType] = useState("");
  useEffect(() => {
    const cid = new URLSearchParams(window.location.search).get("company");
    if (cid) api<Company>(`/companies/${cid}`).then(setCompany).catch(() => {});
  }, []);
  const qs = new URLSearchParams({ ...(company ? { company_id: String(company.id) } : {}), ...(type ? { event_type: type } : {}) });
  const { data, error, loading, reload } = useApi<{ events: Ev[]; types: string[] }>(`/events?${qs}`);

  const [form, setForm] = useState({ event_type: "major_contract", event_date: "", title: "", summary: "", source_reference: "", source_url: "" });
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState<Error | null>(null);
  const save = async () => {
    if (!company) return;
    setSaving(true); setSaveErr(null);
    try {
      await post("/events", { company_id: company.id, ...form, summary: form.summary || null, source_reference: form.source_reference || null, source_url: form.source_url || null });
      setForm({ ...form, title: "", summary: "", source_reference: "", source_url: "" });
      reload();
    } catch (e) { setSaveErr(e as Error); } finally { setSaving(false); }
  };
  const remove = async (id: number) => { await api(`/events/${id}`, { method: "DELETE" }); reload(); };

  const byYear: Record<string, Ev[]> = {};
  data?.events.forEach((e) => (byYear[e.event_date.slice(0, 4)] ??= []).push(e));
  return (
    <>
      <PageHeader title="Corporate events" subtitle="Corporate events, each with its source."
        actions={<>
          <CompanyPicker value={company} onChange={setCompany} placeholder="Filter by company…" />
          {company && <Button variant="ghost" onClick={() => setCompany(null)}>All companies</Button>}
          <Select value={type} onChange={setType} options={[{ value: "", label: "All event types" }, ...(data?.types ?? []).map((t) => ({ value: t, label: titleCase(t) }))]} />
        </>} />
      <div className="grid gap-4 xl:grid-cols-[1fr_340px]">
        <div>
          <ErrorBox error={error} />
          {loading && !data ? <Loading /> : !data?.events.length ? <Empty>No events for this filter.</Empty> : Object.entries(byYear).sort(([a], [b]) => b.localeCompare(a)).map(([y, evs]) => (
            <div key={y} className="mb-4">
              <div className="num mb-1.5 text-[12px] font-semibold text-ink-3">{y}</div>
              <Card pad={false}>
                {evs.map((e) => (
                  <div key={e.id} className="flex gap-3 border-b border-line px-3.5 py-2 last:border-0">
                    <div className="num w-[86px] shrink-0 text-[12px] text-ink-3">{fmtDate(e.event_date)}</div>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2"><Badge>{titleCase(e.event_type)}</Badge>
                        <Link href={`/companies/${e.company_id}`} className="text-[12px] text-ink-2 hover:text-accent">{e.company_name}</Link><SampleBadge show={e.is_sample} /></div>
                      <div className="mt-0.5 text-ink">{e.title}</div>
                      <div className="text-[11px] text-ink-3">
                        {e.source_reference}{e.source_document_id && <> · <Link className="text-accent" href={`/documents/${e.source_document_id}?page=${e.page ?? 1}`}>p.{e.page}</Link></>}
                        {e.source_url && <> · <a className="text-accent" href={e.source_url} target="_blank" rel="noreferrer">link</a></>}
                        {" · "}{e.extraction_method}{e.confidence !== null && e.extraction_method !== "curated" ? ` (confidence ${e.confidence})` : ""}
                      </div>
                    </div>
                    {!e.is_sample && <button onClick={() => remove(e.id)} className="text-ink-3 hover:text-critical" title="Delete"><Trash2 size={13} /></button>}
                  </div>))}
              </Card>
            </div>))}
        </div>
        <Card title="Add event manually" subtitle="Every event must cite its source.">
          {!company ? <Notice>Select a company first.</Notice> : (
            <div className="space-y-2">
              <div className="text-[12px] text-ink-2">For <b>{company.name}</b></div>
              <Select className="w-full" value={form.event_type} onChange={(v) => setForm({ ...form, event_type: v })} options={(data?.types ?? []).map((t) => ({ value: t, label: titleCase(t) }))} />
              <input type="date" className={inputCls} value={form.event_date} onChange={(e) => setForm({ ...form, event_date: e.target.value })} />
              <input className={inputCls} placeholder="Title" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
              <textarea className={inputCls + " h-20 py-1.5"} placeholder="Summary (optional)" value={form.summary} onChange={(e) => setForm({ ...form, summary: e.target.value })} />
              <input className={inputCls} placeholder="Source reference (e.g. Reg. 30 filing, 12-Jan-2026)" value={form.source_reference} onChange={(e) => setForm({ ...form, source_reference: e.target.value })} />
              <input className={inputCls} placeholder="Source URL (optional)" value={form.source_url} onChange={(e) => setForm({ ...form, source_url: e.target.value })} />
              <Button variant="primary" onClick={save} disabled={saving || !form.title || !form.event_date || !(form.source_reference || form.source_url)}><Plus size={13} />Add event</Button>
              <ErrorBox error={saveErr} />
              <div className="text-[11px] text-ink-3">Or upload an announcement PDF under Documents and use “Extract events”.</div>
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
