export function fmtNum(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return v.toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** INR crore with Indian digit grouping. */
export function fmtCr(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined) return "—";
  return `₹${fmtNum(v, digits)} cr`;
}

export function fmtUnit(v: number | null | undefined, unit?: string | null, digits?: number): string {
  if (v === null || v === undefined) return "—";
  switch (unit) {
    case "%":
      return `${fmtNum(v, digits ?? 1)}%`;
    case "x":
      return `${fmtNum(v, digits ?? 2)}x`;
    case "days":
      return `${fmtNum(v, digits ?? 0)} d`;
    case "INR crore":
      return fmtCr(v, digits ?? 0);
    case "INR":
      return `₹${fmtNum(v, digits ?? 2)}`;
    case "index":
      return fmtNum(v, digits ?? 2);
    default:
      if (unit?.startsWith("%")) return `${fmtNum(v, digits ?? 1)}%`;
      return fmtNum(v, digits ?? 2) + (unit && unit !== "score" ? ` ${unit}` : "");
  }
}

export function fmtDate(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

const ACRONYMS: Record<string, string> = { Ocf: "OCF", Ebitda: "EBITDA", Ebit: "EBIT", Dsri: "DSRI", Rpt: "RPT", Dso: "DSO",
  Dio: "DIO", Fcf: "FCF", Roe: "ROE", Roce: "ROCE", Roa: "ROA", Eps: "EPS", Ml: "ML", Pbt: "PBT", Llm: "LLM", Cfo: "CFO" };
export const titleCase = (s?: string | null) =>
  (s ?? "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()).replace(/\b[A-Z][a-z]+\b/g, (w) => ACRONYMS[w] ?? w)
    .replace(/(?!^)\b(Of|And|To|The|In|For|On|Vs)\b/g, (w) => w.toLowerCase());

export const SEVERITIES = ["critical", "high", "moderate", "low", "informational"] as const;
export type Severity = (typeof SEVERITIES)[number];
export const sevRank = (s: string) => ({ critical: 4, high: 3, moderate: 2, low: 1, informational: 0 })[s] ?? 0;
