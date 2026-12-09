"use client";

import { Microscope, Star } from "lucide-react";
import { useState } from "react";
import { api, post } from "@/lib/api";
import { titleCase } from "@/lib/format";
import type { Company } from "@/lib/types";
import { LinkButton, PageHeader, SampleBadge, Segmented, cx } from "./ui";

export function WatchButton({ companyId, watched: initial, onChange, size = "md" }: {
  companyId: number; watched: boolean; onChange?: (w: boolean) => void; size?: "sm" | "md";
}) {
  const [watched, setWatched] = useState(initial);
  const [busy, setBusy] = useState(false);
  const toggle = async () => {
    setBusy(true);
    try {
      if (watched) await api(`/watchlist/${companyId}`, { method: "DELETE" });
      else await post("/watchlist", { company_id: companyId });
      setWatched(!watched);
      onChange?.(!watched);
    } finally { setBusy(false); }
  };
  return (
    <button onClick={toggle} disabled={busy} aria-pressed={watched}
      title={watched ? "Remove from watchlist" : "Add to watchlist"}
      className={cx("inline-flex items-center justify-center gap-1.5 rounded-lg border font-medium transition-colors disabled:opacity-50",
        size === "sm" ? "h-7 w-7 border-transparent hover:bg-elevated" : "h-[34px] border-line bg-elevated px-3 text-[13px] text-ink hover:bg-hover")}>
      <Star size={size === "sm" ? 14 : 14} className={watched ? "fill-warning text-warning" : "text-ink-3"} />
      {size === "md" && (watched ? "Watching" : "Watch")}
    </button>
  );
}

export function CompanyHeader({ c, basis, onBasis, watched, crumbs }: {
  c: Company; basis: string; onBasis: (b: string) => void; watched: boolean; crumbs?: { href: string; label: string }[];
}) {
  const bases = c.consolidations?.length ? c.consolidations : ["consolidated"];
  return (
    <PageHeader crumbs={crumbs ?? [{ href: "/companies", label: "Companies" }]}
      title={<>{c.name}<SampleBadge show={c.is_sample} /></>}
      meta={<>
        <span className="num rounded-md bg-elevated px-1.5 py-0.5 text-[12px] text-ink">{c.nse_symbol}</span>
        <span>{c.is_sample ? "Fictional — no exchange listing" : c.exchange ?? "NSE"}</span>
        <span>{c.industry_group}{c.sector ? ` · ${c.sector}` : ""}</span>
        <span>Latest period <span className="num text-ink-2">FY{c.latest_fiscal_year}</span> (31 Mar {c.latest_fiscal_year})</span>
        {c.statement_model !== "industrial" && <span className="text-warning">{titleCase(c.statement_model)} statement model</span>}
      </>}
      actions={<>
        {bases.length > 1
          ? <Segmented label="Statement basis" value={basis} onChange={onBasis} options={bases.map((b) => ({ value: b, label: titleCase(b) }))} />
          : <span className="rounded-lg border border-line px-2.5 py-1.5 text-[12px] text-ink-3" title="Only basis available for this company">{titleCase(bases[0])}</span>}
        <WatchButton companyId={c.id} watched={watched} />
        <LinkButton href={`/investigations/new?company=${c.id}`}><Microscope size={14} />Investigate</LinkButton>
      </>} />
  );
}
