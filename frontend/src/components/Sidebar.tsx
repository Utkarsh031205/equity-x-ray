"use client";

import {
  Bot, Building2, CalendarClock, FileSearch, Flag, FolderSearch, Gauge, Landmark, LineChart, Menu, Scale, Settings, Star, X,
} from "lucide-react";
import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useApi } from "@/lib/api";
import { cx } from "./ui";

const GROUPS = [
  { label: "Workspace", items: [
    { href: "/", label: "Dashboard", icon: Gauge },
    { href: "/watchlist", label: "Watchlist", icon: Star },
    { href: "/investigations", label: "Investigations", icon: FolderSearch },
  ] },
  { label: "Research", items: [
    { href: "/companies", label: "Companies", icon: Building2 },
    { href: "/analysis", label: "Financials", icon: LineChart },
    { href: "/red-flags", label: "Red Flags", icon: Flag },
    { href: "/governance", label: "Governance", icon: Landmark },
  ] },
  { label: "Intelligence", items: [
    { href: "/documents", label: "Documents", icon: FileSearch },
    { href: "/benchmarking", label: "Benchmarking", icon: Scale },
    { href: "/events", label: "Events", icon: CalendarClock },
  ] },
  { label: "AI", items: [{ href: "/assistant", label: "Research Assistant", icon: Bot }] },
];

type Health = { status: string; model: string; gemini_configured: boolean };

export function Sidebar() {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const { data, error } = useApi<Health>("/health", { poll: 30000 });
  const isActive = (href: string) => (href === "/" ? path === "/" : path.startsWith(href));
  const item = (href: string, label: string, Icon: typeof Gauge) => {
    const active = isActive(href);
    return (
      <Link key={href} href={href} aria-current={active ? "page" : undefined} onClick={() => setOpen(false)}
        className={cx("relative flex items-center gap-2.5 rounded-md px-2.5 py-[6px] text-[13px] transition-colors",
          active ? "bg-elevated text-ink" : "text-ink-2 hover:bg-elevated/60 hover:text-ink")}>
        {active && <span className="absolute -left-3 top-1.5 bottom-1.5 w-[2px] rounded-full bg-accent" />}
        <Icon size={15} strokeWidth={1.75} className={active ? "text-ink" : "text-ink-3"} aria-hidden />
        {label}
      </Link>
    );
  };
  const brand = (
    <Link href="/" onClick={() => setOpen(false)} className="flex items-center gap-2 px-2.5">
      <span className="grid h-6 w-6 place-items-center rounded-md bg-accent text-[11px] font-bold text-white">X</span>
      <span className="text-[14.5px] font-semibold tracking-[-0.01em] text-ink">EquityX-Ray</span>
    </Link>
  );
  const body = (
    <>
      <nav aria-label="Primary" className="flex-1 space-y-5 overflow-y-auto">
        {GROUPS.map((g) => (
          <div key={g.label}>
            <div className="mb-1 px-2.5 text-[11px] font-medium uppercase tracking-[0.08em] text-ink-3">{g.label}</div>
            <div className="space-y-px">{g.items.map((i) => item(i.href, i.label, i.icon))}</div>
          </div>
        ))}
      </nav>
      <div className="space-y-2 border-t border-line pt-3">
        {item("/settings", "Settings", Settings)}
        <div className="flex items-center gap-2 px-2.5 text-[12px] text-ink-3" title="Single configured LLM (GEMINI_MODEL)">
          <span className={cx("h-1.5 w-1.5 shrink-0 rounded-full",
            error ? "bg-critical" : data?.gemini_configured ? "bg-positive" : "bg-warning")} />
          <span className="truncate">{error ? "API offline" : data ? (data.gemini_configured ? data.model : "Gemini not configured") : "Connecting…"}</span>
        </div>
      </div>
    </>
  );
  return (
    <>
      {/* small screens: top bar + slide-in drawer */}
      <header className="sticky top-0 z-40 flex items-center justify-between border-b border-line bg-sidebar px-4 py-3 md:hidden">
        {brand}
        <button onClick={() => setOpen(true)} aria-label="Open navigation" className="rounded-md p-1.5 text-ink-2 hover:bg-elevated"><Menu size={18} /></button>
      </header>
      {open && (
        <div className="fixed inset-0 z-50 md:hidden" role="dialog" aria-modal="true">
          <div className="absolute inset-0 bg-black/60" onClick={() => setOpen(false)} />
          <aside className="fade-in absolute inset-y-0 left-0 flex w-[260px] flex-col border-r border-line bg-sidebar px-3 py-5">
            <div className="mb-6 flex items-center justify-between">{brand}
              <button onClick={() => setOpen(false)} aria-label="Close navigation" className="rounded-md p-1 text-ink-3 hover:text-ink"><X size={17} /></button></div>
            {body}
          </aside>
        </div>
      )}
      {/* desktop */}
      <aside className="sticky top-0 hidden h-screen w-[220px] shrink-0 flex-col border-r border-line bg-sidebar px-3 py-5 md:flex">
        <div className="mb-6">{brand}</div>
        {body}
      </aside>
    </>
  );
}
