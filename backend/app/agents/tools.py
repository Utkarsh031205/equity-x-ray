"""Deterministic tools available to agents. Each agent has an explicit allow-list (see specs.py).

Outputs are compact (rounded, limited years) to keep token usage low; they carry provenance so the LLM can
cite them and the report can link back to statements, red flags, disclosures and document pages."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from google.genai import types
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.anomaly_detection.findings import SEVERITY_RANK
from app.database.models import Company, Document, DocumentDisclosure, FinancialRatio, RedFlag
from app.document_intelligence.retrieval import search
from app.services import benchmark_service, company_service, financial_service, governance_service

KEY_METRICS = ["revenue", "ebitda", "net_profit", "operating_cash_flow", "free_cash_flow", "total_debt",
               "trade_receivables", "inventory", "total_equity"]
KEY_RATIOS = ["revenue_growth", "ebitda_margin", "net_profit_margin", "roce", "roe", "debt_to_equity",
              "interest_coverage", "current_ratio", "ocf_to_net_profit", "fcf_margin", "dso", "dio",
              "receivables_growth", "accruals_ratio"]


def _r(v, n=2):
    return None if v is None else round(float(v), n)


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    fn: Callable[..., dict]

    def declaration(self) -> types.FunctionDeclaration:
        return types.FunctionDeclaration(name=self.name, description=self.description,
                                         parameters_json_schema=self.parameters)


TOOLS: dict[str, Tool] = {}


def tool(name: str, description: str, parameters: dict):
    def deco(fn):
        TOOLS[name] = Tool(name, description, parameters, fn)
        return fn
    return deco


_cid = {"company_id": {"type": "integer", "description": "EquityX-Ray company id"}}


@tool("search_companies", "Find companies by name or NSE/BSE symbol.",
      {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]})
def search_companies(db: Session, query: str) -> dict:
    return {"companies": [{"company_id": c["id"], "name": c["name"], "symbol": c["nse_symbol"],
                           "industry": c["industry_group"], "is_sample": c["is_sample"],
                           "latest_fiscal_year": c["latest_fiscal_year"]}
                          for c in company_service.search_companies(db, query, limit=8)]}


@tool("get_company_profile", "Company identity, industry group, data note and latest reporting period.",
      {"type": "object", "properties": _cid, "required": ["company_id"]})
def get_company_profile(db: Session, company_id: int) -> dict:
    c = company_service.get_company(db, company_id)
    if c is None:
        return {"error": f"company {company_id} not found"}
    return {k: c[k] for k in ("id", "name", "nse_symbol", "industry_group", "sector", "statement_model",
                              "description", "is_sample", "data_note", "latest_fiscal_year")}


@tool("get_financial_summary", "Key reported/derived line items (INR crore) for recent fiscal years.",
      {"type": "object", "properties": {**_cid, "years": {"type": "integer", "description": "1-10, default 5"},
                                        "consolidation": {"type": "string", "enum": ["consolidated", "standalone"]}},
       "required": ["company_id"]})
def get_financial_summary(db: Session, company_id: int, years: int = 5, consolidation: str = "consolidated") -> dict:
    from app.financial_engine.calculator import Calculator
    fin = financial_service.load_financials(db, company_id, consolidation)
    if not fin.years:
        return {"error": "no financial statements available", "consolidation": consolidation}
    calc = Calculator(fin)
    yrs = fin.years[-max(1, min(int(years), 10)):]
    rows = {}
    for code in KEY_METRICS:
        series = {}
        for fy in yrs:
            v = fin.value(code, fy)
            if v is None:
                r = calc.compute(code, fy) if code in ("ebitda", "free_cash_flow", "total_debt") else None
                v = r.value if r is not None and r.usable else None
            series[f"FY{fy}"] = _r(v, 1)
        rows[code] = series
    return {"company_id": company_id, "consolidation": consolidation, "unit": "INR crore",
            "metrics": rows, "source": "financial_statements (see provenance in company dashboard)"}


@tool("get_ratios", "Deterministic financial ratios with formulas and validation status for recent years.",
      {"type": "object", "properties": {**_cid, "codes": {"type": "array", "items": {"type": "string"}},
                                        "years": {"type": "integer"},
                                        "consolidation": {"type": "string", "enum": ["consolidated", "standalone"]}},
       "required": ["company_id"]})
def get_ratios(db: Session, company_id: int, codes: list[str] | None = None, years: int = 5,
               consolidation: str = "consolidated") -> dict:
    codes = codes or KEY_RATIOS
    rows = db.scalars(select(FinancialRatio).where(
        FinancialRatio.company_id == company_id, FinancialRatio.consolidation == consolidation,
        FinancialRatio.ratio_code.in_(codes)).order_by(FinancialRatio.fiscal_year)).all()
    if not rows:
        return {"error": "no ratios available"}
    yrs = sorted({r.fiscal_year for r in rows})[-max(1, min(int(years), 10)):]
    out: dict[str, dict] = {}
    for r in rows:
        if r.fiscal_year not in yrs:
            continue
        e = out.setdefault(r.ratio_code, {"unit": r.unit, "formula": r.formula, "values": {}, "notes": {}})
        e["values"][f"FY{r.fiscal_year}"] = _r(r.value) if r.status in ("valid", "approximate") else None
        if r.status not in ("valid",):
            e["notes"][f"FY{r.fiscal_year}"] = r.status + (f": {r.note}" if r.note else "")
    for e in out.values():
        if not e["notes"]:
            e.pop("notes")
    return {"company_id": company_id, "consolidation": consolidation, "ratios": out}


@tool("get_red_flags", "Persisted red-flag findings (rules, statistics, ML, peers, governance) for a company.",
      {"type": "object", "properties": {**_cid, "categories": {"type": "array", "items": {"type": "string"}},
                                        "min_severity": {"type": "string",
                                                         "enum": ["informational", "low", "moderate", "high",
                                                                  "critical"]},
                                        "recent_years": {"type": "integer"}},
       "required": ["company_id"]})
def get_red_flags(db: Session, company_id: int, categories: list[str] | None = None, min_severity: str = "low",
                  recent_years: int = 3) -> dict:
    q = select(RedFlag).where(RedFlag.company_id == company_id)
    if categories:
        q = q.where(RedFlag.category.in_(categories))
    flags = db.scalars(q).all()
    latest = max((f.fiscal_year or 0 for f in flags if f.category != "governance"), default=0)
    out = []
    for f in flags:
        if SEVERITY_RANK[f.severity] < SEVERITY_RANK[min_severity]:
            continue
        if f.category != "governance" and f.fiscal_year and f.fiscal_year <= latest - recent_years:
            continue
        out.append({"red_flag_id": f.id, "category": f.category, "rule": f.rule_code, "title": f.title,
                    "severity": f.severity, "fiscal_year": f.fiscal_year, "metric": f.metric,
                    "value": _r(f.current_value, 3), "unit": f.unit, "methodology": f.methodology[:400],
                    # benign and concerning alternatives, so interpretation weighs both
                    "potential_explanations": f.potential_explanations[:4]})
    out.sort(key=lambda x: (-SEVERITY_RANK[x["severity"]], -(x["fiscal_year"] or 0)))
    return {"company_id": company_id, "count": len(out), "red_flags": out[:25],
            "disclaimer": "Indicators for further investigation, not evidence of fraud."}


@tool("get_governance", "Governance timeline, promoter holding/pledge series and governance findings.",
      {"type": "object", "properties": _cid, "required": ["company_id"]})
def get_governance(db: Session, company_id: int) -> dict:
    series = governance_service.series(db, company_id)
    tl = governance_service.timeline(db, company_id)
    return {"company_id": company_id,
            "promoter_holding": {s["period"]: s["value"] for s in series["promoter_holding"][-5:]},
            "promoter_pledge_pct_of_holding": {s["period"]: s["value"] for s in series["promoter_pledge"][-5:]},
            "timeline": [{"date": t["date"], "type": t["type"], "title": t["title"],
                          "source": t["source"].get("source_reference"), "page": t["source"].get("page")}
                         for t in tl if t["kind"] == "governance" or t["type"] != "quarterly_results"][:25]}


@tool("search_documents", "Search processed annual reports/disclosures; returns passages with page numbers.",
      {"type": "object", "properties": {**_cid, "query": {"type": "string"},
                                        "k": {"type": "integer", "description": "1-8"}},
       "required": ["query"]})
def search_documents(db: Session, query: str, company_id: int | None = None, k: int = 5, **ctx) -> dict:
    hits = search(db, query, company_id=company_id, k=max(1, min(int(k), 8)),
                  investigation_id=ctx.get("investigation_id"), agent=ctx.get("agent"))
    return {"query": query, "passages": [
        {"chunk_id": h.chunk_id, "document": h.document_name, "document_id": h.document_id, "page": h.page,
         "section": h.section, "fiscal_year": h.fiscal_year, "text": h.text[:1200], "retrieval": h.methods}
        for h in hits]}


@tool("get_document_disclosures", "Deterministically located disclosures (auditor opinion, emphasis of matter, "
      "contingent liabilities, related parties, risks) with pages.",
      {"type": "object", "properties": _cid, "required": ["company_id"]})
def get_document_disclosures(db: Session, company_id: int) -> dict:
    rows = db.execute(select(DocumentDisclosure, Document).join(Document).where(
        Document.company_id == company_id).order_by(Document.fiscal_year.desc().nulls_last(),
                                                    DocumentDisclosure.page_number)).all()
    docs = db.scalars(select(Document).where(Document.company_id == company_id)).all()
    return {"documents": [{"document_id": d.id, "name": d.original_filename, "type": d.doc_type,
                           "fiscal_year": d.fiscal_year, "pages": d.page_count} for d in docs],
            "disclosures": [{"document_id": d.id, "document": d.original_filename, "page": x.page_number,
                             "type": x.disclosure_type, "opinion": (x.attributes or {}).get("opinion"),
                             "excerpt": x.excerpt[:500]}
                            for x, d in rows if x.disclosure_type != "pledge"][:30]}


@tool("compare_with_peers", "Benchmark a company against its industry peers on a common fiscal year.",
      {"type": "object", "properties": {**_cid, "metrics": {"type": "array", "items": {"type": "string"}}},
       "required": ["company_id"]})
def compare_with_peers(db: Session, company_id: int, metrics: list[str] | None = None) -> dict:
    res = benchmark_service.compare_with_peers(db, company_id, metrics)
    names = {str(c["id"]): c["name"] for c in res["companies"]}
    return {"fiscal_year": res["fiscal_year"], "warnings": res["warnings"],
            "table": [{"metric": t["metric"], "unit": t["unit"], "peer_median": _r(t["median"]),
                       "values": {names[k]: _r(v["value"]) for k, v in t["values"].items()},
                       "focus_percentile": t["values"].get(str(company_id), {}).get("percentile")}
                      for t in res["table"]],
            "peer_flags": res["peer_flags"]}


SCREENS = {
    "receivables_outpacing_revenue": "Receivables growth exceeds revenue growth by >15 pp in the latest year",
    "declining_cash_conversion": "OCF/net profit fell for two consecutive years and is below 1.0",
    "rising_leverage": "Debt-to-equity up >0.3x over two years",
    "declining_margins": "EBITDA margin down >300 bps over two years",
    "weak_interest_coverage": "Interest coverage below 3x in the latest year",
}


@tool("screen_companies", "Screen all companies with a predefined deterministic forensic screen.",
      {"type": "object", "properties": {"screen": {"type": "string", "enum": list(SCREENS)}},
       "required": ["screen"]})
def screen_companies(db: Session, screen: str) -> dict:
    if screen not in SCREENS:
        return {"error": f"unknown screen; choose one of {list(SCREENS)}"}
    ratios = db.scalars(select(FinancialRatio).where(FinancialRatio.consolidation == "consolidated",
                                                     FinancialRatio.ratio_code.in_(
                                                         ["receivables_growth", "revenue_growth", "ocf_to_net_profit",
                                                          "debt_to_equity", "ebitda_margin", "interest_coverage"]))).all()
    data: dict[int, dict[str, dict[int, float | None]]] = {}
    for r in ratios:
        ok = r.status in ("valid", "approximate")
        data.setdefault(r.company_id, {}).setdefault(r.ratio_code, {})[r.fiscal_year] = r.value if ok else None
    hits = []
    for cid, d in data.items():
        fy = max((y for s in d.values() for y in s), default=None)
        if fy is None:
            continue
        g = lambda code, y: d.get(code, {}).get(y)  # noqa: E731
        match, detail = False, {}
        if screen == "receivables_outpacing_revenue":
            rg, recg = g("revenue_growth", fy), g("receivables_growth", fy)
            if None not in (rg, recg) and recg - rg > 15:
                match, detail = True, {"receivables_growth": _r(recg), "revenue_growth": _r(rg)}
        elif screen == "declining_cash_conversion":
            a, b, c = g("ocf_to_net_profit", fy - 2), g("ocf_to_net_profit", fy - 1), g("ocf_to_net_profit", fy)
            if None not in (a, b, c) and c < b < a and c < 1:
                match, detail = True, {f"FY{fy - 2}": _r(a), f"FY{fy - 1}": _r(b), f"FY{fy}": _r(c)}
        elif screen == "rising_leverage":
            a, c = g("debt_to_equity", fy - 2), g("debt_to_equity", fy)
            if None not in (a, c) and c - a > 0.3:
                match, detail = True, {f"FY{fy - 2}": _r(a), f"FY{fy}": _r(c)}
        elif screen == "declining_margins":
            a, c = g("ebitda_margin", fy - 2), g("ebitda_margin", fy)
            if None not in (a, c) and (c - a) * 100 < -300:
                match, detail = True, {f"FY{fy - 2}": _r(a), f"FY{fy}": _r(c)}
        elif screen == "weak_interest_coverage":
            c = g("interest_coverage", fy)
            if c is not None and c < 3:
                match, detail = True, {f"FY{fy}": _r(c)}
        if match:
            co = db.get(Company, cid)
            hits.append({"company_id": cid, "name": co.name, "symbol": co.nse_symbol, "fiscal_year": fy,
                         "is_sample": co.is_sample, **detail})
    return {"screen": screen, "definition": SCREENS[screen], "matches": hits,
            "universe_note": "Screens run over companies loaded in EquityX-Ray only."}


def run_tool(db: Session, name: str, args: dict, allowed: set[str] | None = None, **ctx) -> dict:
    if allowed is not None and name not in allowed:
        return {"error": f"tool '{name}' is not permitted for this agent"}
    t = TOOLS.get(name)
    if t is None:
        return {"error": f"unknown tool '{name}'"}
    props = set(t.parameters.get("properties", {}))
    clean = {k: v for k, v in (args or {}).items() if k in props}
    try:
        if name == "search_documents":
            return t.fn(db, **clean, **ctx)
        return t.fn(db, **clean)
    except TypeError as e:
        return {"error": f"invalid arguments for {name}: {e}"}
    except Exception as e:
        db.rollback()
        return {"error": f"{name} failed: {type(e).__name__}: {e}"}


def any_company_with(db: Session, text_: str) -> int | None:
    c = db.scalar(select(Company).where(or_(Company.name.ilike(f"%{text_}%"), Company.nse_symbol.ilike(text_))))
    return c.id if c else None
