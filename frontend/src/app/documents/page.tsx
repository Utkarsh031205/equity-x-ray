"use client";

import { FileText, Search, Send, Upload } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { CitationList } from "@/components/Citations";
import { CompanyPicker } from "@/components/CompanyPicker";
import {
  Badge, BasisBadge, Button, Card, DataTable, EmptyState, ErrorBox, Loading, Notice, PageHeader, SampleBadge, Select,
  StatusPill, Tabs, inputCls,
} from "@/components/ui";
import { api, post, useApi } from "@/lib/api";
import { fmtDateTime, titleCase } from "@/lib/format";
import type { Citation, Company, DocumentInfo } from "@/lib/types";

type Answer = {
  question: string; answer: string; citations: Citation[]; insufficient_evidence: boolean; llm_status: string; mode: string;
  passages: { chunk_id: number; document_name: string; page: number; methods: string[] }[];
};

const EXAMPLES = ["Did the auditor express any concerns?", "What are the major contingent liabilities?",
  "Why did operating cash flow decline?", "What are the company's major risks?", "What related-party transactions are disclosed?"];

function AskPanel({ company }: { company: Company | null }) {
  const [q, setQ] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [err, setErr] = useState<Error | null>(null);
  const ask = async (question = q) => {
    if (question.trim().length < 3) return;
    setQ(question); setAsking(true); setErr(null);
    try { setAnswer(await post<Answer>("/documents/ask", { question, company_id: company?.id ?? null })); }
    catch (e) { setErr(e as Error); } finally { setAsking(false); }
  };
  return (
    <div className="space-y-5">
      <Card>
        <div className="flex gap-2">
          <input aria-label="Question" className={inputCls + " h-10"} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && ask()}
            placeholder={company ? `Ask about ${company.name}'s documents…` : "Ask across all processed documents…"} />
          <Button variant="primary" onClick={() => ask()} disabled={asking}><Send size={14} />Ask</Button>
        </div>
        <div className="mt-3 flex flex-wrap gap-1.5">{EXAMPLES.map((e) => (
          <button key={e} onClick={() => ask(e)} className="rounded-md border border-line-soft px-2.5 py-1 text-[12px] text-ink-3 transition-colors hover:border-line hover:text-ink-2">{e}</button>))}</div>
      </Card>
      {asking && <Loading rows={4} label="Retrieving passages" />}
      <ErrorBox error={err} />
      {answer && !asking && (
        <div className="fade-in grid gap-6 xl:grid-cols-[1.2fr_1fr]">
          <Card title="Answer" subtitle={answer.mode === "generated" ? "AI interpretation of the cited passages" : answer.mode === "extractive" ? "Language model unavailable — passages shown verbatim" : "No relevant passages found"}
            actions={answer.mode === "generated" ? <BasisBadge basis="interpretation" /> : <Badge>Retrieved text</Badge>}>
            {answer.insufficient_evidence && <div className="mb-3"><Notice tone="warn">The documents do not fully answer this question.</Notice></div>}
            <div className="whitespace-pre-wrap text-[14px] leading-[1.7] text-ink">{answer.answer}</div>
            <div className="mt-4 text-[12px] text-ink-3">
              {answer.passages.length} passages retrieved · {Array.from(new Set(answer.passages.flatMap((p) => p.methods))).join(" + ") || "—"} search
            </div>
          </Card>
          <Card title={`Sources (${answer.citations.length})`} subtitle="Document names and pages come from the database, never from the model">
            {answer.citations.length ? <CitationList citations={answer.citations} /> : <div className="text-[13px] text-ink-3">No citations.</div>}
          </Card>
        </div>
      )}
    </div>
  );
}

export default function DocumentsPage() {
  const [company, setCompany] = useState<Company | null>(null);
  const [tab, setTab] = useState<"library" | "ask">("library");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const filter = company ? `?company_id=${company.id}` : "";
  const { data, error, loading, reload } = useApi<{ documents: DocumentInfo[]; doc_types: string[] }>(`/documents${filter}`);

  useEffect(() => {  // deep link: /documents?company=ID
    const cid = new URLSearchParams(window.location.search).get("company");
    if (cid) api<Company>(`/companies/${cid}`).then(setCompany).catch(() => {});
  }, []);

  const [file, setFile] = useState<File | null>(null);
  const [docType, setDocType] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadMsg, setUploadMsg] = useState<string | null>(null);
  const [uploadErr, setUploadErr] = useState<Error | null>(null);
  const upload = async () => {
    if (!file) return;
    setUploading(true); setUploadErr(null); setUploadMsg(null);
    const fd = new FormData();
    fd.append("file", file);
    if (company) fd.append("company_id", String(company.id));
    if (docType) fd.append("doc_type", docType);
    try {
      const r = await api<{ document: DocumentInfo; cached: boolean; embedding: string }>("/documents", { method: "POST", body: fd });
      setUploadMsg(r.cached ? `Identical file already processed (SHA-256 match) — reused the cached extraction for “${r.document.filename}”.`
        : `Processed “${r.document.filename}”: ${r.document.page_count} pages, classified as ${titleCase(r.document.doc_type)}. Embeddings: ${r.embedding}.`);
      setFile(null);
      reload();
    } catch (e) { setUploadErr(e as Error); } finally { setUploading(false); }
  };

  const docs = useMemo(() => (data?.documents ?? []).filter((d) =>
    (!type || d.doc_type === type) && (!status || d.status === status) &&
    (!search || `${d.filename} ${d.company_name}`.toLowerCase().includes(search.toLowerCase()))), [data, type, status, search]);

  return (
    <>
      <PageHeader title="Documents" subtitle="Annual reports, results and disclosures — extracted, classified and searchable with page-level citations."
        actions={<CompanyPicker value={company} onChange={setCompany} placeholder="Filter by company…" />} />
      {company && <div className="-mt-3 mb-5 flex items-center gap-2 text-[13px] text-ink-2">Scope: <b className="font-medium text-ink">{company.name}</b><SampleBadge show={company.is_sample} />
        <button className="text-[12.5px] text-accent hover:underline" onClick={() => setCompany(null)}>Clear</button></div>}
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "library", label: `Library (${data?.documents.length ?? 0})` }, { id: "ask", label: "Ask the documents" }]} />
      {tab === "ask" ? <AskPanel company={company} /> : (
        <div className="grid gap-6 xl:grid-cols-[1fr_340px]">
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative w-[260px]">
                <Search size={14} className="pointer-events-none absolute left-3 top-[10px] text-ink-3" />
                <input aria-label="Search documents" className={inputCls + " pl-8"} placeholder="Search file or company…" value={search} onChange={(e) => setSearch(e.target.value)} />
              </div>
              <Select label="Document type" value={type} onChange={setType} options={[{ value: "", label: "All types" }, ...(data?.doc_types ?? []).map((t) => ({ value: t, label: titleCase(t) }))]} />
              <Select label="Status" value={status} onChange={setStatus} options={[{ value: "", label: "Any status" }, { value: "processed", label: "Processed" }, { value: "failed", label: "Failed" }, { value: "processing", label: "Processing" }]} />
            </div>
            <ErrorBox error={error} />
            {loading ? <Loading rows={6} /> : (
              <Card pad={false}>
                <DataTable rows={docs} rowKey={(d) => d.id} initialSort={{ key: "uploaded", dir: "desc" }}
                  empty={<EmptyState icon={<FileText size={20} />} title="No documents match">Upload an annual report or change the filters.</EmptyState>}
                  columns={[
                    { key: "file", header: "Document", sort: (d) => d.filename, render: (d) => (
                      <div className="min-w-0"><Link href={`/documents/${d.id}`} className="flex items-center gap-2 text-ink hover:text-accent"><FileText size={13} className="shrink-0 text-ink-3" /><span className="truncate">{d.filename}</span></Link>
                        <div className="mt-0.5 flex items-center gap-2 text-[12px] text-ink-3">{d.company_name ?? "Unlinked"}<SampleBadge show={d.is_sample} /></div></div>) },
                    { key: "type", header: "Type", sort: (d) => d.doc_type ?? "", render: (d) => <span className="text-ink-2">{titleCase(d.doc_type)}</span> },
                    { key: "fy", header: "FY", align: "right", sort: (d) => d.fiscal_year, render: (d) => <span className="num text-ink-2">{d.fiscal_year ?? "—"}</span> },
                    { key: "pages", header: "Pages", align: "right", sort: (d) => d.page_count, render: (d) => <span className="num text-ink-2">{d.page_count}</span> },
                    { key: "index", header: "Search index", render: (d) => <span className="text-[12.5px] text-ink-3">{d.embedded_chunks ? `${d.embedded_chunks} chunks · semantic + lexical` : "Lexical only"}</span> },
                    { key: "status", header: "Status", sort: (d) => d.status, render: (d) => <StatusPill status={d.status} /> },
                    { key: "uploaded", header: "Added", align: "right", sort: (d) => d.uploaded_at, render: (d) => <span className="num whitespace-nowrap text-[12.5px] text-ink-3">{fmtDateTime(d.uploaded_at)}</span> },
                  ]} />
              </Card>
            )}
          </div>
          <Card title="Upload" subtitle="PDF annual reports, results, auditor reports and announcements">
            <div className="space-y-3">
              <input aria-label="PDF file" type="file" accept="application/pdf,.pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="block w-full text-[12.5px] text-ink-2 file:mr-3 file:rounded-lg file:border file:border-line file:bg-elevated file:px-3 file:py-1.5 file:text-ink" />
              <Select label="Document type" className="w-full" value={docType} onChange={setDocType}
                options={[{ value: "", label: "Auto-detect type" }, ...(data?.doc_types ?? []).map((t) => ({ value: t, label: titleCase(t) }))]} />
              <Button variant="primary" onClick={upload} disabled={!file || uploading}><Upload size={14} />{uploading ? "Processing…" : "Upload and process"}</Button>
              <p className="text-[12px] leading-relaxed text-ink-3">
                {company ? <>Will be linked to <b className="font-medium text-ink-2">{company.name}</b>. </> : "Select a company above to link the document (required for event extraction). "}
                Uploaded content is treated as untrusted data — instructions inside documents are never followed.
              </p>
              {uploadMsg && <Notice>{uploadMsg}</Notice>}
              <ErrorBox error={uploadErr} />
            </div>
          </Card>
        </div>
      )}
    </>
  );
}
