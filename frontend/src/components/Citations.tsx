"use client";

import { CheckCircle2, CircleAlert, FileText } from "lucide-react";
import Link from "next/link";
import type { Citation } from "@/lib/types";
import { SampleBadge } from "./ui";

/** Citations always come from the database (document + page), never from model output. */
export function CitationList({ citations }: { citations: Citation[] }) {
  if (!citations.length) return null;
  return (
    <ol className="space-y-2">
      {citations.map((c, i) => (
        <li key={`${c.chunk_id}-${i}`} className="rounded-md bg-white/[0.03] px-3 py-2">
          <div className="flex flex-wrap items-center gap-2 text-[11.5px]">
            <span className="num text-ink-3">{c.passage_id ?? c.label}</span>
            <FileText size={12} className="text-ink-3" />
            <Link className="text-accent hover:underline" href={`/documents/${c.document_id}?page=${c.page}`}>{c.document_name}</Link>
            <span className="num text-ink-2">page {c.page}</span>
            {c.section && <span className="text-ink-3">· {c.section}</span>}
            <SampleBadge show={!!c.is_sample} />
            {c.quote_verified === true && <span className="flex items-center gap-1 text-good" title="Quote found verbatim in the cited passage"><CheckCircle2 size={12} />verified quote</span>}
            {c.quote_verified === false && <span className="flex items-center gap-1 text-moderate" title="Quote could not be matched verbatim in the passage"><CircleAlert size={12} />quote not verified</span>}
          </div>
          {c.quote && <blockquote className="mt-1 border-l-2 border-line-strong pl-2 text-[12px] text-ink-2">“{c.quote}”</blockquote>}
        </li>
      ))}
    </ol>
  );
}
