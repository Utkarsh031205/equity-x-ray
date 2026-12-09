"use client";

import {
  AlertTriangle, ArrowDown, ArrowUp, ArrowUpDown, BarChart3, ChevronRight, Cpu, FileText, Info, Landmark, Minus,
  Ruler, ShieldCheck, Sigma, Sparkles, Users,
} from "lucide-react";
import Link from "next/link";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { titleCase } from "@/lib/format";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

/* ───────────────────────────── layout ───────────────────────────── */

export function PageHeader({ title, subtitle, actions, crumbs, meta }: {
  title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; crumbs?: { href: string; label: string }[]; meta?: ReactNode;
}) {
  return (
    <div className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {crumbs && (
          <nav aria-label="Breadcrumb" className="mb-2 flex items-center gap-1 text-[12.5px] text-ink-3">
            {crumbs.map((c, i) => (
              <span key={c.href} className="flex items-center gap-1">
                {i > 0 && <ChevronRight size={12} />}
                <Link href={c.href} className="hover:text-ink-2">{c.label}</Link>
              </span>
            ))}
          </nav>
        )}
        <h1 className="flex flex-wrap items-center gap-2.5 text-[22px] font-semibold tracking-[-0.02em] text-ink">{title}</h1>
        {subtitle && <div className="mt-1 text-[13.5px] text-ink-2">{subtitle}</div>}
        {meta && <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[12.5px] text-ink-3">{meta}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({ title, actions, children, className, pad = true, subtitle, id }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean; subtitle?: ReactNode; id?: string;
}) {
  return (
    <section id={id} className={cx("rounded-[10px] border border-line bg-card", className)}>
      {(title || actions) && (
        <header className="flex items-start justify-between gap-3 border-b border-line-soft px-[18px] py-3">
          <div className="min-w-0">
            <h2 className="text-[14px] font-medium text-ink">{title}</h2>
            {subtitle && <div className="mt-0.5 text-[12.5px] text-ink-3">{subtitle}</div>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={pad ? "p-[18px]" : ""}>{children}</div>
    </section>
  );
}

export function SectionLabel({ children, className }: { children: ReactNode; className?: string }) {
  return <h3 className={cx("mb-2 text-[12.5px] font-medium text-ink-3", className)}>{children}</h3>;
}

export function KV({ k, v, mono }: { k: ReactNode; v: ReactNode; mono?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line-soft py-2 last:border-0">
      <span className="text-ink-3">{k}</span>
      <span className={cx("text-right text-ink", mono && "num")}>{v}</span>
    </div>
  );
}

/* ───────────────────────────── feedback ───────────────────────────── */

export function Tooltip({ content, children, className }: { content: ReactNode; children: ReactNode; className?: string }) {
  return (
    <span className={cx("tip inline-flex", className)} tabIndex={0} aria-label={typeof content === "string" ? content : undefined}>
      {children}
      <span role="tooltip" className="tip-body">{content}</span>
    </span>
  );
}

export function InfoTip({ content }: { content: ReactNode }) {
  return <Tooltip content={content}><Info size={12.5} className="text-ink-3 hover:text-ink-2" aria-hidden /></Tooltip>;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("skeleton", className ?? "h-4 w-full")} aria-hidden />;
}

/** Skeleton placeholder sized like the content it replaces. */
export function Loading({ label = "Loading", rows = 4 }: { label?: string; rows?: number }) {
  return (
    <div role="status" aria-label={label} className="space-y-3 py-2">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className={cx("h-4", ["w-[92%]", "w-[76%]", "w-[84%]", "w-[64%]"][i % 4])} />
      ))}
      <span className="sr-only">{label}…</span>
    </div>
  );
}

export function EmptyState({ title, children, action, icon }: { title: ReactNode; children?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
      <div className="mb-3 text-ink-3">{icon ?? <BarChart3 size={20} />}</div>
      <div className="text-[14px] font-medium text-ink">{title}</div>
      {children && <div className="mt-1 max-w-[440px] text-[13px] text-ink-3">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** Short empty message. */
export function Empty({ children }: { children: ReactNode }) {
  return <div className="px-6 py-10 text-center text-[13px] text-ink-3">{children}</div>;
}

export function ErrorBox({ error }: { error: Error | null | undefined }) {
  if (!error) return null;
  return (
    <div role="alert" className="flex items-start gap-2.5 rounded-lg border border-critical/30 bg-critical/[0.06] px-3.5 py-2.5 text-[13px] text-ink">
      <AlertTriangle size={15} className="mt-0.5 shrink-0 text-critical" />
      <span>{error.message}</span>
    </div>
  );
}

export function Notice({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "warn" }) {
  return (
    <div className={cx("flex items-start gap-2.5 rounded-lg border px-3.5 py-2.5 text-[13px] text-ink-2",
      tone === "warn" ? "border-warning/25 bg-warning/[0.05]" : "border-line bg-elevated/60")}>
      {tone === "warn" ? <AlertTriangle size={14} className="mt-0.5 shrink-0 text-warning" /> : <Info size={14} className="mt-0.5 shrink-0 text-accent" />}
      <div className="min-w-0">{children}</div>
    </div>
  );
}

/* ───────────────────────────── badges ───────────────────────────── */

const SEV = {
  critical: { dot: "bg-sev-critical", label: "Critical", text: "text-sev-critical" },
  high: { dot: "bg-sev-high", label: "High", text: "text-sev-high" },
  moderate: { dot: "bg-sev-moderate", label: "Moderate", text: "text-sev-moderate" },
  low: { dot: "bg-sev-low", label: "Low", text: "text-ink-2" },
  informational: { dot: "bg-sev-info", label: "Info", text: "text-ink-3" },
} as const;

/** Severity is never colour-only: dot + word. */
export function SeverityBadge({ severity }: { severity: string; compact?: boolean }) {
  const s = SEV[severity as keyof typeof SEV] ?? SEV.informational;
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap text-[12.5px] font-medium", s.text)}>
      <span className={cx("h-2 w-2 shrink-0 rounded-full", s.dot)} />{s.label}
    </span>
  );
}

export function SampleBadge({ show = true }: { show?: boolean }) {
  if (!show) return null;
  return (
    <Tooltip content="Fictional sample company — synthetic figures for demonstration, not real financial data.">
      <span className="rounded border border-line px-1.5 py-px text-[10.5px] font-medium tracking-wide text-ink-3">SAMPLE</span>
    </Tooltip>
  );
}

const METHOD: Record<string, { icon: typeof Ruler; label: string; tip: string }> = {
  financial: { icon: Ruler, label: "Rule-based", tip: "Deterministic accounting rule with a documented threshold." },
  statistical: { icon: Sigma, label: "Statistical", tip: "Robust z-score or trend test against the company's own history." },
  ml: { icon: Cpu, label: "Machine learning", tip: "Isolation Forest outlier across the company universe." },
  peer: { icon: Users, label: "Peer comparison", tip: "Outlier versus industry peers on a common reporting period." },
  governance: { icon: Landmark, label: "Governance", tip: "Rule applied to governance disclosures." },
  data_quality: { icon: ShieldCheck, label: "Data validation", tip: "Accounting identity or reconciliation check failed." },
  ai: { icon: Sparkles, label: "AI interpretation", tip: "Language-model reasoning about evidence — not evidence itself." },
};

/** How a finding was produced. AI interpretation is visually distinct (dashed) from detected evidence. */
export function MethodBadge({ method }: { method: string }) {
  const m = METHOD[method] ?? { icon: Ruler, label: titleCase(method), tip: "" };
  const Icon = m.icon;
  return (
    <Tooltip content={m.tip}>
      <span className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-md px-1.5 py-[2px] text-[11.5px]",
        method === "ai" ? "border border-dashed border-accent/45 text-accent" : "bg-elevated text-ink-2")}>
        <Icon size={11.5} aria-hidden />{m.label}
      </span>
    </Tooltip>
  );
}

export function Badge({ children, tone = "neutral", title }: { children: ReactNode; tone?: "neutral" | "accent" | "good" | "warn" | "bad"; title?: string }) {
  const t = {
    neutral: "bg-elevated text-ink-2", accent: "bg-accent/10 text-accent", good: "bg-positive/10 text-positive",
    warn: "bg-warning/10 text-warning", bad: "bg-critical/10 text-critical",
  }[tone];
  return <span title={title} className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-md px-1.5 py-[2px] text-[11.5px] font-medium", t)}>{children}</span>;
}

/** Evidence basis of a statement: data, document or AI interpretation. */
export function BasisBadge({ basis }: { basis: string }) {
  if (basis === "interpretation") return <MethodBadge method="ai" />;
  return basis === "document"
    ? <Badge tone="accent" title="Supported by a cited document passage"><FileText size={11} />Document</Badge>
    : <Badge tone="neutral" title="Directly supported by deterministic financial data or red-flag evidence"><BarChart3 size={11} />Data</Badge>;
}

export function StatusPill({ status }: { status: string }) {
  const dot: Record<string, string> = {
    completed: "bg-positive", partial: "bg-warning", failed: "bg-critical", running: "bg-accent pulse-dot",
    queued: "bg-ink-3", interrupted: "bg-negative", pending: "bg-ink-3/40", skipped: "bg-ink-3/40", processed: "bg-positive",
    processing: "bg-accent pulse-dot", uploaded: "bg-ink-3",
  };
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-[12.5px] text-ink-2">
      <span className={cx("h-1.5 w-1.5 rounded-full", dot[status] ?? "bg-ink-3")} />{titleCase(status)}
    </span>
  );
}

/* ───────────────────────────── controls ───────────────────────────── */

const BTN = {
  primary: "bg-accent text-white hover:bg-[#5a9cf7] border-transparent",
  secondary: "bg-elevated text-ink border-line hover:bg-hover",
  ghost: "bg-transparent text-ink-2 border-transparent hover:text-ink hover:bg-elevated",
  danger: "bg-critical/10 text-critical border-critical/30 hover:bg-critical/20",
};
const btnCls = (variant: keyof typeof BTN, size: "sm" | "md") => cx(
  "inline-flex items-center justify-center gap-1.5 rounded-lg border font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40",
  size === "sm" ? "h-7 px-2.5 text-[12.5px]" : "h-[34px] px-3.5 text-[13px]", BTN[variant]);

export function Button({ children, onClick, variant = "secondary", disabled, type = "button", size = "md", title }: {
  children: ReactNode; onClick?: () => void; variant?: keyof typeof BTN; disabled?: boolean; type?: "button" | "submit";
  size?: "sm" | "md"; title?: string;
}) {
  return <button type={type} onClick={onClick} disabled={disabled} title={title} className={btnCls(variant, size)}>{children}</button>;
}

export function LinkButton({ href, children, variant = "primary", size = "md" }: { href: string; children: ReactNode; variant?: keyof typeof BTN; size?: "sm" | "md" }) {
  return <Link href={href} className={btnCls(variant, size)}>{children}</Link>;
}

/** Destructive or quota-consuming actions ask first. */
export function ConfirmButton({ children, title, body, confirmLabel = "Confirm", onConfirm, variant = "secondary", size = "md" }: {
  children: ReactNode; title: string; body: ReactNode; confirmLabel?: string; onConfirm: () => void | Promise<void>;
  variant?: keyof typeof BTN; size?: "sm" | "md";
}) {
  const [open, setOpen] = useState(false);
  const confirmRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    confirmRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);
  return (
    <>
      <Button variant={variant} size={size} onClick={() => setOpen(true)}>{children}</Button>
      {open && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/55 p-4" onClick={() => setOpen(false)}>
          <div role="dialog" aria-modal="true" aria-labelledby="confirm-title" onClick={(e) => e.stopPropagation()}
            className="fade-in w-full max-w-[420px] rounded-xl border border-line bg-elevated p-5 shadow-2xl">
            <h2 id="confirm-title" className="text-[15px] font-semibold text-ink">{title}</h2>
            <div className="mt-2 text-[13px] text-ink-2">{body}</div>
            <div className="mt-5 flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
              <button ref={confirmRef} className={btnCls(variant === "danger" ? "danger" : "primary", "md")}
                onClick={async () => { setOpen(false); await onConfirm(); }}>{confirmLabel}</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

export const inputCls =
  "h-[34px] w-full rounded-lg border border-line bg-bg px-3 text-[13px] text-ink placeholder:text-ink-3 outline-none transition-colors focus:border-accent/70";

export function Select({ value, onChange, options, className, label }: {
  value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; className?: string; label?: string;
}) {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}
      className={cx(inputCls.replace("w-full ", "w-auto "), "pr-8", className)}>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

/** Segmented control — period selectors (3Y / 5Y / All) and small option sets. */
export function Segmented<T extends string>({ value, onChange, options, label }: {
  value: T; onChange: (v: T) => void; options: { value: T; label: string }[]; label?: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg border border-line bg-bg p-0.5">
      {options.map((o) => (
        <button key={o.value} role="radio" aria-checked={value === o.value} onClick={() => onChange(o.value)}
          className={cx("rounded-md px-2.5 py-1 text-[12px] font-medium transition-colors",
            value === o.value ? "bg-elevated text-ink" : "text-ink-3 hover:text-ink-2")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div role="tablist" className="mb-6 flex gap-6 overflow-x-auto border-b border-line">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={cx("-mb-px whitespace-nowrap border-b-2 pb-2.5 pt-1 text-[13.5px] transition-colors",
            value === t.id ? "border-accent font-medium text-ink" : "border-transparent text-ink-3 hover:text-ink-2")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

/* ───────────────────────────── metrics ───────────────────────────── */

/** KPI card: current value, previous-period comparison with semantic arrow, tooltip explaining the metric. */
export function KpiCard({ label, value, delta, deltaLabel, good, tooltip, footnote, muted }: {
  label: string; value: ReactNode; delta?: string | null; deltaLabel?: string; good?: boolean | null;
  tooltip?: ReactNode; footnote?: ReactNode; muted?: boolean;
}) {
  const Arrow = good === null || good === undefined ? Minus : delta?.startsWith("-") ? ArrowDown : ArrowUp;
  return (
    <div className="rounded-[10px] border border-line bg-card px-4 py-3.5">
      <div className="flex items-center gap-1.5 text-[12.5px] text-ink-2">
        <span className="truncate">{label}</span>{tooltip && <InfoTip content={tooltip} />}
      </div>
      <div className={cx("num mt-2 text-[22px] font-medium leading-none", muted ? "text-ink-3" : "text-ink")}>{value}</div>
      <div className="mt-2.5 flex items-center gap-1.5 text-[12px]">
        {delta ? (
          <span className={cx("num inline-flex items-center gap-0.5", good === true ? "text-positive" : good === false ? "text-negative" : "text-ink-3")}>
            <Arrow size={12} aria-hidden />{delta.replace(/^-/, "")}
          </span>
        ) : <span className="text-ink-3">—</span>}
        {deltaLabel && <span className="text-ink-3">{deltaLabel}</span>}
        {footnote}
      </div>
    </div>
  );
}

export function Stat({ label, value, sub, title }: { label: ReactNode; value: ReactNode; sub?: ReactNode; title?: string }) {
  return (
    <div className="min-w-0 rounded-[10px] border border-line bg-card px-4 py-3.5" title={title}>
      <div className="truncate text-[12.5px] text-ink-2">{label}</div>
      <div className="num mt-2 text-[24px] font-medium leading-none text-ink">{value}</div>
      {sub && <div className="mt-2 truncate text-[12px] text-ink-3">{sub}</div>}
    </div>
  );
}

export function StatRow({ children, cols = 5 }: { children: ReactNode; cols?: number }) {
  return (
    <div className={cx("grid grid-cols-2 gap-3", { 3: "md:grid-cols-3", 4: "md:grid-cols-4", 5: "md:grid-cols-3 xl:grid-cols-5" }[cols])}>
      {children}
    </div>
  );
}

/* ───────────────────────────── data table ───────────────────────────── */

export type Column<T> = {
  key: string; header: ReactNode; render: (row: T) => ReactNode; sort?: (row: T) => number | string | null;
  align?: "left" | "right"; className?: string;
};

/** Sortable table with keyboard-accessible headers and clickable rows. */
export function DataTable<T>({ columns, rows, rowKey, onRowClick, activeKey, empty, initialSort, maxHeight }: {
  columns: Column<T>[]; rows: T[]; rowKey: (r: T) => string | number; onRowClick?: (r: T) => void;
  activeKey?: string | number | null; empty?: ReactNode; initialSort?: { key: string; dir: "asc" | "desc" }; maxHeight?: number;
}) {
  const [sort, setSort] = useState(initialSort ?? null);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = columns.find((c) => c.key === sort.key);
    if (!col?.sort) return rows;
    const val = col.sort;
    return [...rows].sort((a, b) => {
      const x = val(a), y = val(b);
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      const r = x < y ? -1 : x > y ? 1 : 0;
      return sort.dir === "asc" ? r : -r;
    });
  }, [rows, sort, columns]);
  if (!rows.length) return <>{empty ?? <Empty>No rows.</Empty>}</>;
  const toggle = (k: string) => setSort((s) => (s?.key === k ? { key: k, dir: s.dir === "asc" ? "desc" : "asc" } : { key: k, dir: "desc" }));
  return (
    <div className="overflow-auto" style={maxHeight ? { maxHeight } : undefined}>
      <table className="dt">
        <thead>
          <tr>
            {columns.map((c) => {
              const active = sort?.key === c.key;
              return (
                <th key={c.key} className={cx(c.align === "right" && "r", c.className)} data-sortable={c.sort ? "" : undefined}
                  aria-sort={active ? (sort!.dir === "asc" ? "ascending" : "descending") : undefined}>
                  {c.sort ? (
                    <button onClick={() => toggle(c.key)} className={cx("inline-flex items-center gap-1", c.align === "right" && "flex-row-reverse")}>
                      {c.header}
                      {active ? (sort!.dir === "asc" ? <ArrowUp size={11} /> : <ArrowDown size={11} />) : <ArrowUpDown size={11} className="opacity-40" />}
                    </button>
                  ) : c.header}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => {
            const k = rowKey(r);
            return (
              <tr key={k} data-active={activeKey === k ? "true" : undefined} data-clickable={onRowClick ? "" : undefined}
                onClick={onRowClick ? () => onRowClick(r) : undefined}
                onKeyDown={onRowClick ? (e) => { if (e.key === "Enter") onRowClick(r); } : undefined}
                tabIndex={onRowClick ? 0 : undefined}>
                {columns.map((c) => <td key={c.key} className={cx(c.align === "right" && "r", c.className)}>{c.render(r)}</td>)}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export const Disclaimer = () => (
  <p className="mt-10 max-w-[820px] border-t border-line-soft pt-4 text-[12px] leading-relaxed text-ink-3">
    Red flags are rule-based or statistical indicators that warrant further investigation — they are not evidence of
    fraud, misstatement or wrongdoing, and legitimate business reasons often explain them. Nothing in EquityX-Ray is
    investment advice.
  </p>
);
