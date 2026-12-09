"use client";

import { ChevronLeft, ChevronRight, Download, Sparkles, Zap } from "lucide-react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import {
  Badge, Button, Card, ConfirmButton, ErrorBox, KV, Loading, Notice, PageHeader, SampleBadge, Segmented, cx,
} from "@/components/ui";
import { api, post, useApi } from "@/lib/api";
import { fmtDateTime, titleCase } from "@/lib/format";
import type { DocumentInfo } from "@/lib/types";

type Detail = DocumentInfo & {
  disclosures: { type: string; page: number; excerpt: string; attributes: Record<string, string> | null }[];
  sections: { title: string; page: number }[];
};

function DocumentInner() {
  const { id } = useParams<{ id: string }>();
  const { data: d, error, loading, reload } = useApi<Detail>(`/documents/${id}`);
  const initialPage = Number(useSearchParams().get("page")) || 1;
  const [page, setPage] = useState(initialPage);
  const [view, setView] = useState<"text" | "pdf">("text");
  const pg = useApi<{ text: string; extraction_method: string }>(`/documents/${id}/pages/${page}`);
  const [msg, setMsg] = useState<string | null>(null);
  const [actErr, setActErr] = useState<Error | null>(null);

  const extract = async () => {
    setActErr(null);
    try {
      const r = await post<{ method: string; llm_status: string; created: { title: string }[] }>(`/documents/${id}/extract-events`, {});
      setMsg(`Event extraction (${r.method === "llm" ? "Gemini" : `rule-based fallback — LLM ${r.llm_status}`}): ${r.created.length} new event(s) added to the company timeline.`);
    } catch (e) { setActErr(e as Error); }
  };
  const embed = async () => {
    setActErr(null);
    try { const r = await api<{ embedded: number }>(`/documents/${id}/embed`, { method: "POST" }); setMsg(`${r.embedded} chunk(s) embedded for semantic search.`); reload(); }
    catch (e) { setActErr(e as Error); }
  };

  if (loading) return <Loading rows={10} />;
  if (error || !d) return <ErrorBox error={error ?? new Error("Document not found")} />;
  const go = (p: number) => setPage(Math.min(Math.max(1, p), d.page_count ?? 1));
  return (
    <>
      <PageHeader crumbs={[{ href: "/documents", label: "Documents" }]}
        title={<>{d.filename}<SampleBadge show={d.is_sample} /></>}
        meta={<>
          <span>{titleCase(d.doc_type)}{d.doc_type_confidence !== null ? ` (classifier confidence ${d.doc_type_confidence})` : ""}</span>
          <span className="num">{d.page_count} pages</span>
          {d.fiscal_year && <span className="num">FY{d.fiscal_year}</span>}
          {d.company_id && <Link className="text-accent hover:underline" href={`/companies/${d.company_id}`}>{d.company_name}</Link>}
        </>}
        actions={<>
          <ConfirmButton title="Generate embeddings?" confirmLabel="Embed" onConfirm={embed}
            body="Creates Gemini embeddings for semantic search. This uses embedding requests from your daily quota; lexical search works without it.">
            <Zap size={14} />Embed
          </ConfirmButton>
          <ConfirmButton title="Extract corporate events?" confirmLabel="Extract" onConfirm={extract}
            body="Uses one Gemini request to extract dated events with page references (rule-based fallback if unavailable).">
            <Sparkles size={14} />Extract events
          </ConfirmButton>
          <a href={`/api/documents/${id}/file`} target="_blank" rel="noreferrer"><Button><Download size={14} />Original PDF</Button></a>
        </>} />
      {msg && <div className="mb-4"><Notice>{msg}</Notice></div>}
      <ErrorBox error={actErr} />
      <div className="grid gap-6 xl:grid-cols-[280px_1fr_360px]">
        <div className="space-y-6">
          <Card title="Sections" pad={false}>
            <nav aria-label="Document sections" className="max-h-[420px] overflow-y-auto py-1.5">
              {d.sections.map((s, i) => (
                <button key={i} onClick={() => go(s.page)}
                  className={cx("flex w-full justify-between gap-2 px-[18px] py-1.5 text-left text-[12.5px] transition-colors hover:bg-elevated/60",
                    s.page === page ? "text-ink" : "text-ink-2")}>
                  <span className="truncate">{s.title}</span><span className="num shrink-0 text-ink-3">p.{s.page}</span>
                </button>))}
              {!d.sections.length && <div className="px-[18px] py-3 text-[12.5px] text-ink-3">No headings detected.</div>}
            </nav>
          </Card>
          <Card title="Processing">
            <KV k="Status" v={titleCase(d.status)} />
            <KV k="SHA-256" v={<span className="num text-[11.5px]">{d.sha256.slice(0, 14)}…</span>} />
            <KV k="Size" v={`${(d.size_bytes / 1024).toFixed(0)} KB`} />
            <KV k="Text extraction" v={Object.entries((d.extraction_summary?.pages_by_method as Record<string, number>) ?? {}).map(([k, v]) => `${k} ${v}`).join(", ")} />
            <KV k="Chunks" v={String(d.extraction_summary?.chunks ?? "—")} />
            <KV k="Embeddings" v={d.embedded_chunks ? `${d.embedded_chunks}` : "None"} />
            <KV k="Added" v={fmtDateTime(d.uploaded_at)} />
          </Card>
        </div>

        <Card pad={false} title={<span className="num">Page {page} of {d.page_count}</span>}
          subtitle={view === "text" && pg.data ? `Extracted with ${pg.data.extraction_method}` : "Original document"}
          actions={<>
            <Segmented label="View" value={view} onChange={setView} options={[{ value: "text", label: "Extracted text" }, { value: "pdf", label: "PDF" }]} />
            <Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => go(page - 1)} title="Previous page"><ChevronLeft size={15} /></Button>
            <Button size="sm" variant="ghost" disabled={page >= (d.page_count ?? 1)} onClick={() => go(page + 1)} title="Next page"><ChevronRight size={15} /></Button>
          </>}>
          {view === "pdf" ? (
            <iframe key={page} title={`${d.filename} page ${page}`} src={`/api/documents/${id}/file#page=${page}`} className="h-[760px] w-full rounded-b-[10px] bg-white" />
          ) : (
            <div className="p-[18px]">
              {pg.data?.extraction_method === "ocr_required" && <div className="mb-3"><Notice tone="warn">Scanned page without a text layer. Install the OCR extra and re-upload to extract it.</Notice></div>}
              {pg.loading ? <Loading rows={10} /> : <pre className="max-h-[720px] overflow-auto whitespace-pre-wrap font-sans text-[13.5px] leading-[1.75] text-ink-2">{pg.data?.text}</pre>}
            </div>
          )}
        </Card>

        <Card title="Extracted disclosures" subtitle="Located deterministically · click to open the page" pad={false}>
          <div className="max-h-[820px] overflow-y-auto">
            {d.disclosures.map((x, i) => (
              <button key={i} onClick={() => { go(x.page); setView("text"); }}
                className={cx("block w-full border-b border-line-soft px-[18px] py-3 text-left transition-colors last:border-0 hover:bg-elevated/50", x.page === page && "bg-accent/[0.05]")}>
                <div className="flex items-center gap-2 text-[12px]">
                  <Badge tone={x.attributes?.opinion && x.attributes.opinion !== "unmodified" ? "bad" : x.type === "emphasis_of_matter" || x.type === "going_concern" ? "warn" : "neutral"}>
                    {titleCase(x.type)}{x.attributes?.opinion ? `: ${x.attributes.opinion}` : ""}</Badge>
                  <span className="num text-ink-3">page {x.page}</span>
                </div>
                <div className="mt-1.5 line-clamp-3 text-[12.5px] leading-relaxed text-ink-3">{x.excerpt}</div>
              </button>))}
            {!d.disclosures.length && <div className="px-[18px] py-6 text-[13px] text-ink-3">No disclosures located.</div>}
          </div>
        </Card>
      </div>
    </>
  );
}

export default function DocumentPage() {
  return <Suspense fallback={<Loading rows={10} />}><DocumentInner /></Suspense>;
}
