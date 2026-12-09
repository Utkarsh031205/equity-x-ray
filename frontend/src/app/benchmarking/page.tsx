"use client";

import { useEffect, useState } from "react";
import { ConsolidationToggle } from "@/components/Financials";
import { BenchmarkView, type Benchmark } from "@/components/Peers";
import { Button, Card, ErrorBox, Loading, Notice, PageHeader, SampleBadge, cx } from "@/components/ui";
import { post, useApi } from "@/lib/api";

type Group = { id: number; code: string; name: string; sector: string; statement_model: string;
  companies: { id: number; name: string; symbol: string; is_sample: boolean }[] };

export default function BenchmarkingPage() {
  const { data: groups, error } = useApi<{ groups: Group[] }>("/industry-groups");
  const [picked, setSelected] = useState<number[] | null>(null);
  const [cons, setCons] = useState("consolidated");
  const [res, setRes] = useState<{ key: string; data?: Benchmark; error?: Error } | null>(null);
  // default selection: the first industry group with at least two companies
  const selected = picked ?? groups?.groups.find((x) => x.companies.length >= 2)?.companies.map((c) => c.id) ?? [];
  const key = JSON.stringify([selected, cons]);

  useEffect(() => {
    if (selected.length < 2) return;
    post<Benchmark>("/benchmark", { company_ids: selected, consolidation: cons })
      .then((data) => setRes({ key, data })).catch((error) => setRes({ key, error }));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` encodes selected + cons
  }, [key]);
  const busy = selected.length >= 2 && res?.key !== key;
  const result = !busy && selected.length >= 2 ? res?.data ?? null : null;
  const err = !busy ? res?.error ?? null : null;

  const toggle = (id: number) => setSelected(selected.includes(id) ? selected.filter((x) => x !== id) : selected.length >= 12 ? selected : [...selected, id]);
  return (
    <>
      <PageHeader title="Industry benchmarking" subtitle="Compare companies on a common reporting period."
        actions={<ConsolidationToggle value={cons} onChange={setCons} />} />
      <ErrorBox error={error} />
      <div className="grid gap-4 xl:grid-cols-[290px_1fr]">
        <Card title="Select companies" pad={false}>
          {!groups ? <Loading /> : groups.groups.map((g) => (
            <div key={g.id} className="border-b border-line px-3.5 py-2.5 last:border-0">
              <div className="mb-1 flex items-center justify-between">
                <span className="text-[12px] font-semibold text-ink-2">{g.name}</span>
                {g.companies.length > 1 && <Button size="sm" variant="ghost" onClick={() => setSelected(g.companies.map((c) => c.id))}>Group</Button>}
              </div>
              {g.statement_model !== "industrial" && <div className="mb-1 text-[11px] text-ink-3">{g.statement_model} model — industrial ratios n/a</div>}
              {g.companies.length === 0 && <div className="text-[11.5px] text-ink-3">No companies loaded</div>}
              {g.companies.map((c) => (
                <label key={c.id} className={cx("flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 text-[12.5px]", selected.includes(c.id) ? "text-ink" : "text-ink-3")}>
                  <input type="checkbox" checked={selected.includes(c.id)} onChange={() => toggle(c.id)} className="accent-[var(--accent-strong)]" />
                  <span className="truncate">{c.name}</span><SampleBadge show={c.is_sample} />
                </label>))}
            </div>))}
        </Card>
        <div>
          {selected.length < 2 && <Notice>Select at least two companies.</Notice>}
          {busy && <Loading label="Comparing" />}
          <ErrorBox error={err} />
          {result && !busy && <BenchmarkView data={result} />}
        </div>
      </div>
    </>
  );
}
