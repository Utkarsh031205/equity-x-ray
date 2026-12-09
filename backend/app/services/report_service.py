"""Investigation report assembly (JSON) and PDF rendering.

Deterministic sections (financials, ratios, red flags, governance timeline, auditor observations, benchmarks) are
built directly from the database. LLM narrative (executive summary, key findings, agent summaries) is labelled as
interpretation, and every finding carries resolvable evidence references."""
from __future__ import annotations

import io
from datetime import UTC, datetime
from xml.sax.saxutils import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.tools import KEY_METRICS, get_document_disclosures, get_financial_summary, get_ratios
from app.anomaly_detection.findings import DISCLAIMER, SEVERITY_RANK
from app.database.models import Investigation, RedFlag
from app.financial_engine.calculator import ANALYSIS_VERSION
from app.services import benchmark_service, company_service, governance_service

REPORT_RATIOS = ["revenue_growth", "ebitda_margin", "net_profit_margin", "roce", "roe", "debt_to_equity",
                 "interest_coverage", "current_ratio", "ocf_to_net_profit", "fcf_margin", "dso"]
def _label(code: str) -> str:
    from app.financial_engine.calculator import DEFS
    from app.financial_engine.metrics import METRICS
    if code in METRICS:
        return METRICS[code].label
    return DEFS[code].label if code in DEFS else code.replace("_", " ")


NO_ADVICE = ("This report is forensic research, not investment advice. It contains no buy/sell/hold "
             "recommendation or price forecast.")


def build_report(db: Session, inv: Investigation, plan: dict, results: dict, synthesis: dict) -> dict:
    company = company_service.get_company(db, inv.company_id)
    evidence = {e["id"]: e for r in results.values() for e in r.get("evidence", [])}

    def resolve(ids):
        return [{"id": i, "label": evidence[i]["label"], "source": evidence[i]["source"]} for i in ids if i in evidence]

    key_findings = [{**f, "evidence": resolve(f.get("evidence_ids", []))} for f in synthesis.get("key_findings", [])]
    agents = {}
    gaps: list[str] = []
    for a, r in results.items():
        out = r.get("output") or {}
        agents[a] = {"summary": out.get("summary"), "llm_status": r.get("llm_status"), "error": r.get("error"),
                     "fallback": bool(out.get("fallback")),
                     "findings": [{**f, "evidence": resolve(f.get("evidence_ids", []))} for f in out.get("findings", [])]}
        gaps += out.get("data_gaps", [])
    cited_ids = {i for f in key_findings for i in f.get("evidence_ids", [])} | {
        i for a in agents.values() for f in a["findings"] for i in f.get("evidence_ids", [])}

    fin = get_financial_summary(db, inv.company_id, years=5, consolidation=inv.consolidation)
    ratios = get_ratios(db, inv.company_id, codes=REPORT_RATIOS, years=5, consolidation=inv.consolidation)
    flags = db.scalars(select(RedFlag).where(RedFlag.company_id == inv.company_id)).all()
    latest = max((f.fiscal_year or 0 for f in flags if f.category != "governance"), default=0)
    flags = [f for f in flags if f.category == "governance" or f.fiscal_year == latest]
    flags.sort(key=lambda f: -SEVERITY_RANK[f.severity])
    disclosures = get_document_disclosures(db, inv.company_id)
    peers = benchmark_service.compare_with_peers(db, inv.company_id, consolidation=inv.consolidation)
    names = {str(c["id"]): c["name"] for c in peers["companies"]}

    limitations = list(dict.fromkeys(gaps + synthesis.get("limitations", [])))
    if company["is_sample"]:
        limitations.insert(0, "SAMPLE DATA: this company is fictional and all figures are synthetic.")
    degraded = [a for a, r in agents.items() if r["llm_status"] not in ("ok", "cached", "not_needed")]
    if degraded:
        limitations.append(f"LLM interpretation unavailable for: {', '.join(degraded)}; deterministic summaries used.")
    if inv.consolidation != "consolidated":
        limitations.append("Red flags are computed on consolidated statements; the financial tables in this report "
                           f"use the {inv.consolidation} basis.")
    approx = [f"{code} {fy}: {note}" for code, r in ratios.get("ratios", {}).items()
              for fy, note in (r.get("notes") or {}).items()]
    if approx:
        limitations.append("Some ratios are approximations or not computable: " + "; ".join(approx[:6])
                           + ("…" if len(approx) > 6 else ""))

    return {
        "meta": {"investigation_id": inv.id, "generated_at": datetime.now(UTC).isoformat(),
                 "model": inv.model, "prompt_version": inv.prompt_version, "analysis_version": ANALYSIS_VERSION,
                 "investigation_type": inv.investigation_type, "question": inv.question,
                 "consolidation": inv.consolidation, "is_sample": company["is_sample"]},
        "disclaimers": [DISCLAIMER, NO_ADVICE],
        "company_overview": company,
        "scope": {"question": inv.question, "restated_question": plan.get("restated_question"),
                  "rationale": plan.get("rationale"), "steps": plan.get("steps", []),
                  "data_availability": plan.get("data_availability"),
                  "dropped_for_missing_data": plan.get("dropped_for_missing_data", [])},
        "executive_summary": synthesis.get("executive_summary"),
        "synthesis_fallback": bool(synthesis.get("fallback")),
        "key_findings": key_findings,
        "further_investigation": synthesis.get("further_investigation", []),
        "financial_performance": fin,
        "ratio_analysis": ratios,
        "red_flags": [{"id": f.id, "category": f.category, "title": f.title, "severity": f.severity,
                       "fiscal_year": f.fiscal_year, "metric": f.metric, "value": f.current_value, "unit": f.unit,
                       "methodology": f.methodology, "source_reference": f.source_reference[:6]} for f in flags[:20]],
        "governance": {"timeline": governance_service.timeline(db, inv.company_id)[:20],
                       "series": governance_service.series(db, inv.company_id)},
        "auditor_observations": [d for d in disclosures.get("disclosures", [])
                                 if d["type"] in ("auditor_opinion", "emphasis_of_matter", "going_concern",
                                                  "key_audit_matter")],
        "benchmarking": {"fiscal_year": peers["fiscal_year"], "warnings": peers["warnings"],
                         "rows": [{"metric": t["label"], "unit": t["unit"], "median": t["median"],
                                   "values": {names[k]: v["value"] for k, v in t["values"].items()}}
                                  for t in peers["table"]]},
        "agents": agents,
        "evidence": [evidence[i] for i in sorted(cited_ids, key=lambda x: (x.split("-")[0], int(x.split("-")[1])))
                     if i in evidence],
        "limitations": limitations,
    }


# ------------------------------------------------------------------------------------------------ PDF
def _fmt(v, unit=""):
    if v is None:
        return "n/a"
    if isinstance(v, (int, float)):
        return f"{v:,.2f}" + ("%" if unit == "%" else ("x" if unit == "x" else ""))
    return str(v)


def render_pdf(report: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=8.5, leading=11.5)
    small = ParagraphStyle("s", parent=body, fontSize=7.2, leading=9, textColor=colors.HexColor("#444444"))
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], fontSize=16, spaceAfter=6)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=11.5, spaceBefore=10, spaceAfter=4,
                        textColor=colors.HexColor("#0b3a5b"))
    warn = ParagraphStyle("w", parent=body, textColor=colors.HexColor("#9a3412"))
    P = lambda t, st=body: Paragraph(escape(str(t or "")).replace("\n", "<br/>"), st)  # noqa: E731
    sev_color = {"critical": "#991b1b", "high": "#c2410c", "moderate": "#a16207", "low": "#1d4ed8",
                 "informational": "#475569"}

    def table(rows, widths=None, header=True):
        if widths is None and rows and len(rows[0]) > 1:  # full width: wide label column, equal value columns
            n = len(rows[0]) - 1
            widths = [62 * mm] + [(178 - 62) * mm / n] * n
        t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
        t.setStyle(TableStyle([
            ("FONTSIZE", (0, 0), (-1, -1), 7.2), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0") if header else colors.white),
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 1), (-1, -1), "RIGHT")]))
        return t

    m, co = report["meta"], report["company_overview"]
    s: list = []
    s.append(P(f"EquityX-Ray Forensic Investigation — {co['name']}", h1))
    s.append(P(f"{co.get('nse_symbol') or ''} · {co.get('industry_group') or ''} · {m['consolidation']} · "
               f"generated {m['generated_at'][:19]} UTC · model {m['model']} · prompts {m['prompt_version']} · "
               f"engine {m['analysis_version']}", small))
    if m["is_sample"]:
        s.append(P("SAMPLE DATA — fictional company with synthetic figures. Not real financial information.", warn))
    for d in report["disclaimers"]:
        s.append(P(d, small))

    s.append(P("1. Company overview", h2))
    s.append(P(co.get("description") or ""))
    s.append(P("2. Investigation scope", h2))
    sc = report["scope"]
    s.append(P(f"Question: {sc.get('question') or '(full investigation)'}"))
    s.append(P("Agents: " + ", ".join(f"{st['agent']} — {st['objective']}" for st in sc.get("steps", []))))
    if sc.get("dropped_for_missing_data"):
        s.append(P("Not run (no data): " + ", ".join(sc["dropped_for_missing_data"]), small))

    s.append(P("Executive summary" + (" (deterministic — LLM unavailable)" if report["synthesis_fallback"]
                                      else " (AI interpretation of cited evidence)"), h2))
    s.append(P(report.get("executive_summary")))

    fin = report["financial_performance"]
    if "metrics" in fin:
        # JSONB does not preserve key order: render in the canonical order with readable labels
        order = [k for k in KEY_METRICS if k in fin["metrics"]]
        years = sorted(next(iter(fin["metrics"].values())).keys())
        rows = [["INR crore"] + years] + [[_label(k)] + [_fmt(fin["metrics"][k].get(y)) for y in years]
                                         for k in order]
        s.append(P("3. Financial performance", h2))
        s.append(table(rows))
    rt = report["ratio_analysis"].get("ratios", {})
    if rt:
        years = sorted({y for r in rt.values() for y in r["values"]})
        order = [k for k in REPORT_RATIOS if k in rt]
        rows = [["Ratio"] + years] + [[f"{_label(k)} ({rt[k]['unit']})"] +
                                     [_fmt(rt[k]["values"].get(y), rt[k]["unit"]) for y in years] for k in order]
        s.append(P("4. Financial ratio analysis", h2))
        s.append(table(rows))
        s.append(P("Formulas, inputs and validation status for every ratio are available in the application.", small))

    s.append(P("5. Potential red flags (indicators requiring further investigation — not findings of fraud)", h2))
    rows = [["Severity", "Finding", "FY", "Category"]] + [
        [Paragraph(f'<font color="{sev_color[f["severity"]]}">{f["severity"].upper()}</font>', small),
         P(f["title"], small), f["fiscal_year"] or "", f["category"]] for f in report["red_flags"]]
    s.append(table(rows, widths=[20 * mm, 115 * mm, 14 * mm, 25 * mm]))

    s.append(P("6. Corporate governance", h2))
    gv = report["agents"].get("governance", {})
    if gv.get("summary"):
        s.append(P(gv["summary"]))
    rows = [["Date", "Event", "Source"]] + [[t["date"], P(t["title"], small),
                                            P(t["source"].get("source_reference") or "", small)]
                                           for t in report["governance"]["timeline"][:15]]
    s.append(table(rows, widths=[22 * mm, 90 * mm, 62 * mm]))

    s.append(P("7. Auditor observations", h2))
    if report["auditor_observations"]:
        for d in report["auditor_observations"]:
            s.append(P(f"{d['type'].replace('_', ' ')}{' (' + d['opinion'] + ')' if d.get('opinion') else ''} — "
                       f"{d['document']}, page {d['page']}", body))
            s.append(P(d["excerpt"], small))
    else:
        s.append(P("No processed auditor's report is available for this company.", small))

    s.append(P("8. Industry benchmarking", h2))
    bm = report["benchmarking"]
    if bm["rows"]:
        cols = list(bm["rows"][0]["values"].keys())
        rows = [[f"Metric (FY{bm['fiscal_year']})"] + [c[:18] for c in cols] + ["Median"]] + [
            [f"{r['metric']} ({r['unit']})"] + [_fmt(r["values"][c]) for c in cols] + [_fmt(r["median"])]
            for r in bm["rows"]]
        s.append(table(rows))
    for w in bm["warnings"]:
        s.append(P(w, small))

    s.append(P("9. Key findings", h2))
    for f in report["key_findings"]:
        tag = {"data": "DATA", "document": "DOCUMENT", "interpretation": "AI INTERPRETATION"}.get(f.get("basis"), "")
        s.append(Paragraph(f'<font color="{sev_color.get(f["severity"], "#000")}"><b>[{f["severity"].upper()}]</b>'
                           f'</font> <b>{escape(f["title"])}</b> <font size="6.5">({tag})</font>', body))
        s.append(P(f["statement"]))
        if f.get("evidence"):
            s.append(P("Evidence: " + "; ".join(f"{e['id']} {e['label']}" for e in f["evidence"]), small))
    if report.get("further_investigation"):
        s.append(P("Recommended further investigation", h2))
        for x in report["further_investigation"]:
            s.append(P(f"• {x}"))

    s.append(PageBreak())
    s.append(P("10. Supporting evidence and citations", h2))
    for e in report["evidence"]:
        src = e.get("source", {})
        loc = (f"{src.get('document')}, page {src.get('page')}" if src.get("page") else
               ", ".join(f"{k}={v}" for k, v in src.items() if v is not None and k != "query"))
        s.append(P(f"{e['id']} — {e['label']}  [{loc}]", small))
    s.append(P("11. Limitations and missing data", h2))
    for x in report["limitations"]:
        s.append(P(f"• {x}", body))

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=f"EquityX-Ray — {co['name']}")
    doc.build(s)
    return buf.getvalue()
