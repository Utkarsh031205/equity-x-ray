from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import not_found
from app.database.models import Company, Document, FinancialRatio
from app.database.session import get_db
from app.document_intelligence.pipeline import document_to_dict
from app.services import (
    benchmark_service,
    company_service,
    events_service,
    financial_service,
    governance_service,
    redflag_service,
)

router = APIRouter(prefix="/api/companies", tags=["companies"])

CARD_RATIOS = ["revenue_growth", "ebitda_margin", "net_profit_margin", "roce", "roe", "debt_to_equity",
               "interest_coverage", "current_ratio", "ocf_to_net_profit", "fcf_margin"]


def _company(db: Session, cid: int) -> Company:
    c = db.get(Company, cid)
    if c is None:
        not_found("Company")
    return c


@router.get("")
def search(q: str | None = Query(None, max_length=100), limit: int = Query(25, ge=1, le=100),
           db: Session = Depends(get_db)):
    return {"companies": company_service.search_companies(db, q, limit)}


@router.get("/{company_id}")
def get(company_id: int, db: Session = Depends(get_db)):
    _company(db, company_id)
    c = company_service.get_company(db, company_id)
    c["consolidations"] = financial_service.available_consolidations(db, company_id)
    c["exchange"] = "NSE" if c["nse_symbol"] and not c["is_sample"] else ("—" if c["is_sample"] else None)
    c["peers"] = [{"id": p.id, "name": p.name, "symbol": p.nse_symbol}
                  for p in benchmark_service.peers_of(db, company_id)]
    return c


@router.get("/{company_id}/overview")
def overview(company_id: int, consolidation: str = "consolidated", db: Session = Depends(get_db)):
    _company(db, company_id)
    st = financial_service.statements_view(db, company_id, consolidation)
    fin = financial_service.load_financials(db, company_id, consolidation)
    from app.financial_engine.calculator import Calculator
    calc = Calculator(fin)
    trend = []
    for fy in fin.years:
        def v(code):
            r = calc.compute(code, fy)
            return r.value if r.usable else None
        trend.append({"fiscal_year": fy, "revenue": fin.value("revenue", fy), "net_profit": fin.value("net_profit", fy),
                      "ebitda": v("ebitda"), "operating_cash_flow": fin.value("operating_cash_flow", fy),
                      "free_cash_flow": v("free_cash_flow"), "capex": fin.value("capital_expenditure", fy),
                      "total_debt": v("total_debt"), "ebitda_margin": v("ebitda_margin"),
                      "ocf_to_net_profit": v("ocf_to_net_profit"), "trade_receivables": fin.value("trade_receivables", fy),
                      "dso": v("dso"), "net_profit_margin": v("net_profit_margin"), "roce": v("roce"),
                      "roe": v("roe"), "debt_to_equity": v("debt_to_equity"),
                      "interest_coverage": v("interest_coverage"), "net_debt": v("net_debt")})
    latest = fin.years[-1] if fin.years else None
    cards = []
    if latest:
        rows = {r.ratio_code: r for r in db.scalars(select(FinancialRatio).where(
            FinancialRatio.company_id == company_id, FinancialRatio.consolidation == consolidation,
            FinancialRatio.fiscal_year.in_([latest, latest - 1]), FinancialRatio.ratio_code.in_(CARD_RATIOS)))
            if r.fiscal_year == latest}
        prev = {r.ratio_code: r for r in db.scalars(select(FinancialRatio).where(
            FinancialRatio.company_id == company_id, FinancialRatio.consolidation == consolidation,
            FinancialRatio.fiscal_year == latest - 1, FinancialRatio.ratio_code.in_(CARD_RATIOS)))}
        from app.financial_engine.calculator import DEFS
        for code in CARD_RATIOS:
            r = rows.get(code)
            if r is None:
                continue
            p = prev.get(code)
            cards.append({"code": code, "label": DEFS[code].label, "unit": r.unit, "value": r.value,
                          "status": r.status, "note": r.note, "formula": r.formula, "fiscal_year": r.fiscal_year,
                          "previous": p.value if p and p.status in ("valid", "approximate") else None})
    flags = redflag_service.list_flags(db, company_id=company_id, latest_only=True)
    return {"latest_fiscal_year": latest, "consolidation": consolidation, "trend": trend, "ratio_cards": cards,
            "red_flags": flags[:12], "provenance": st["provenance"].get(f"FY{latest}") if latest else None,
            "governance_timeline": governance_service.timeline(db, company_id)[:8],
            "events": events_service.list_events(db, company_id=company_id, limit=8)}


@router.get("/{company_id}/statements")
def statements(company_id: int, consolidation: str = "consolidated", db: Session = Depends(get_db)):
    _company(db, company_id)
    return financial_service.statements_view(db, company_id, consolidation)


@router.get("/{company_id}/ratios")
def ratios(company_id: int, consolidation: str = "consolidated", db: Session = Depends(get_db)):
    _company(db, company_id)
    return financial_service.ratios_view(db, company_id, consolidation)


@router.get("/{company_id}/red-flags")
def red_flags(company_id: int, category: str | None = None, min_severity: str | None = None,
              latest_only: bool = False, db: Session = Depends(get_db)):
    _company(db, company_id)
    return {"red_flags": redflag_service.list_flags(db, company_id=company_id, category=category,
                                                    min_severity=min_severity, latest_only=latest_only)}


@router.get("/{company_id}/governance")
def governance(company_id: int, db: Session = Depends(get_db)):
    _company(db, company_id)
    fin = financial_service.load_financials(db, company_id, "consolidated")
    series = governance_service.series(db, company_id)
    for metric in ("contingent_liabilities", "related_party_transactions"):
        series[metric] = [{"period": f"FY{fy}", "value": fin.value(metric, fy), "source_reference": "financial statements"}
                          for fy in fin.years if fin.value(metric, fy) is not None]
    return {"timeline": governance_service.timeline(db, company_id),
            "series": series,
            "findings": redflag_service.list_flags(db, company_id=company_id, category="governance"),
            "graph": governance_service.entity_graph(db, company_id)}


@router.get("/{company_id}/peers")
def peers(company_id: int, consolidation: str = "consolidated", db: Session = Depends(get_db)):
    _company(db, company_id)
    return benchmark_service.compare_with_peers(db, company_id, consolidation=consolidation)


@router.get("/{company_id}/events")
def events(company_id: int, db: Session = Depends(get_db)):
    _company(db, company_id)
    return {"events": events_service.list_events(db, company_id=company_id)}


@router.get("/{company_id}/documents")
def documents(company_id: int, db: Session = Depends(get_db)):
    _company(db, company_id)
    docs = db.scalars(select(Document).where(Document.company_id == company_id)
                      .order_by(Document.fiscal_year.desc().nulls_last())).all()
    return {"documents": [document_to_dict(d) for d in docs]}
