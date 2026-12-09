"use client";

import { Microscope } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Card, DataTable, EmptyState, ErrorBox, LinkButton, Loading, PageHeader, SampleBadge, Select, StatusPill } from "@/components/ui";
import { useApi } from "@/lib/api";
import { fmtDateTime, fmtNum, titleCase } from "@/lib/format";

type Row = { id: string; company_id: number; company_name: string; symbol: string; is_sample: boolean; type: string; question: string | null;
  status: string; created_at: string; completed_at: string | null; llm_calls: number; input_tokens: number; output_tokens: number; findings: number; model: string };

export default function InvestigationsPage() {
  const { data, error, loading } = useApi<{ investigations: Row[] }>("/investigations", {
    poll: (d) => (d?.investigations.some((i) => i.status === "running" || i.status === "queued") ? 3000 : false),
  });
  const [status, setStatus] = useState("");
  const rows = useMemo(() => (data?.investigations ?? []).filter((r) => !status || r.status === status), [data, status]);
  return (
    <>
      <PageHeader title="Investigations" subtitle="Every investigation is persisted with its plan, module outputs, evidence, token usage and report."
        actions={<LinkButton href="/investigations/new"><Microscope size={14} />New investigation</LinkButton>} />
      <div className="mb-4 flex gap-2">
        <Select label="Status" value={status} onChange={setStatus} options={[{ value: "", label: "All statuses" },
          ...["completed", "partial", "running", "queued", "interrupted", "failed"].map((s) => ({ value: s, label: titleCase(s) }))]} />
      </div>
      <ErrorBox error={error} />
      {loading ? <Loading rows={8} /> : (
        <Card pad={false}>
          <DataTable rows={rows} rowKey={(r) => r.id} initialSort={{ key: "started", dir: "desc" }}
            empty={<EmptyState icon={<Microscope size={20} />} title="No investigations" action={<LinkButton href="/investigations/new">Start one</LinkButton>} />}
            columns={[
              { key: "company", header: "Company", sort: (r) => r.company_name, render: (r) => (
                <div><Link href={`/investigations/${r.id}`} className="text-ink hover:text-accent">{r.company_name}</Link>
                  <div className="num mt-0.5 flex items-center gap-2 text-[12px] text-ink-3">{r.symbol}<SampleBadge show={r.is_sample} /></div></div>) },
              { key: "question", header: "Scope", render: (r) => (
                <div className="max-w-[440px]"><div className="text-ink-2">{titleCase(r.type)}</div>
                  <div className="mt-0.5 truncate text-[12px] text-ink-3">{r.question ?? "No specific question"}</div></div>) },
              { key: "status", header: "Status", sort: (r) => r.status, render: (r) => <StatusPill status={r.status} /> },
              { key: "findings", header: "Findings", align: "right", sort: (r) => r.findings, render: (r) => <span className="num">{r.findings}</span> },
              { key: "calls", header: "Gemini calls", align: "right", sort: (r) => r.llm_calls, render: (r) => <span className="num text-ink-2">{r.llm_calls}</span> },
              { key: "tokens", header: "Tokens in / out", align: "right", sort: (r) => r.input_tokens + r.output_tokens,
                render: (r) => <span className="num text-ink-2">{fmtNum(r.input_tokens, 0)} / {fmtNum(r.output_tokens, 0)}</span> },
              { key: "started", header: "Started", align: "right", sort: (r) => r.created_at, render: (r) => <span className="num whitespace-nowrap text-[12.5px] text-ink-3">{fmtDateTime(r.created_at)}</span> },
            ]} />
        </Card>
      )}
    </>
  );
}
