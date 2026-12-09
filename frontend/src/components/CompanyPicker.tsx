"use client";

import { Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { Company } from "@/lib/types";
import { SampleBadge, cx, inputCls } from "./ui";

export function CompanyPicker({ value, onChange, placeholder = "Search company or NSE symbol…", className }: {
  value?: Company | null; onChange: (c: Company) => void; placeholder?: string; className?: string;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [results, setResults] = useState<Company[]>([]);
  const [hi, setHi] = useState(0);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const t = setTimeout(() => {
      api<{ companies: Company[] }>(`/companies?limit=12&q=${encodeURIComponent(q)}`)
        .then((d) => { setResults(d.companies); setHi(0); }).catch(() => setResults([]));
    }, 150);
    return () => clearTimeout(t);
  }, [q, open]);

  useEffect(() => {
    const h = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);

  const pick = (c: Company) => { onChange(c); setOpen(false); setQ(""); };

  return (
    <div ref={box} className={cx("relative w-[320px]", className)}>
      <Search size={13} className="pointer-events-none absolute left-2.5 top-2.5 text-ink-3" />
      <input className={cx(inputCls, "pl-7")} value={open ? q : value ? `${value.name}` : q}
        placeholder={placeholder} onFocus={() => setOpen(true)}
        onChange={(e) => { setQ(e.target.value); setOpen(true); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setHi((h) => Math.min(h + 1, results.length - 1)); }
          if (e.key === "ArrowUp") { e.preventDefault(); setHi((h) => Math.max(h - 1, 0)); }
          if (e.key === "Enter" && results[hi]) pick(results[hi]);
          if (e.key === "Escape") setOpen(false);
        }} />
      {open && (
        <div className="absolute z-30 mt-1 max-h-[320px] w-full overflow-y-auto rounded-lg border border-line bg-elevated py-1 shadow-2xl">
          {results.length === 0 && <div className="px-3 py-2 text-ink-3">No matches</div>}
          {results.map((c, i) => (
            <button key={c.id} onMouseEnter={() => setHi(i)} onClick={() => pick(c)}
              className={cx("flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left", i === hi && "bg-white/[0.06]")}>
              <span className="min-w-0">
                <span className="block truncate text-ink">{c.name}</span>
                <span className="num block text-[11px] text-ink-3">{c.nse_symbol} · {c.industry_group}</span>
              </span>
              <SampleBadge show={c.is_sample} />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
