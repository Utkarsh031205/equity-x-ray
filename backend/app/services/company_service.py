from __future__ import annotations

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.anomaly_detection.findings import SEVERITY_RANK
from app.database.models import (
    Company,
    CompanyIdentifier,
    Document,
    FinancialStatement,
    Investigation,
    RedFlag,
)


def company_to_dict(c: Company, extra: dict | None = None) -> dict:
    d = {"id": c.id, "name": c.name, "nse_symbol": c.nse_symbol, "bse_code": c.bse_code, "isin": c.isin,
         "industry_group": c.industry_group.name if c.industry_group else None,
         "industry_group_id": c.industry_group_id,
         "sector": c.industry_group.sector if c.industry_group else None,
         "statement_model": c.industry_group.statement_model if c.industry_group else "industrial",
         "description": c.description, "website": c.website, "is_sample": c.is_sample, "data_note": c.data_note}
    if extra:
        d.update(extra)
    return d


def search_companies(db: Session, q: str | None, limit: int = 25) -> list[dict]:
    stmt = select(Company)
    if q and q.strip():
        term = q.strip()
        like = f"%{term}%"
        ident = select(CompanyIdentifier.company_id).where(CompanyIdentifier.value.ilike(like))
        stmt = stmt.where(or_(Company.name.ilike(like), Company.nse_symbol.ilike(like), Company.bse_code.ilike(like),
                              Company.isin.ilike(like), Company.id.in_(ident),
                              func.similarity(Company.name, term) > 0.25))
        stmt = stmt.order_by(case((Company.nse_symbol.ilike(term), 0), else_=1),
                             func.similarity(Company.name, term).desc(), Company.name)
    else:
        stmt = stmt.order_by(Company.name)
    companies = db.scalars(stmt.limit(limit)).all()
    return [company_to_dict(c, summary_stats(db, c.id)) for c in companies]


def summary_stats(db: Session, company_id: int) -> dict:
    latest = db.scalar(select(func.max(FinancialStatement.fiscal_year)).where(
        FinancialStatement.company_id == company_id, FinancialStatement.period_type == "annual"))
    sev = db.execute(select(RedFlag.severity, func.count()).where(
        RedFlag.company_id == company_id,
        or_(RedFlag.fiscal_year == latest, RedFlag.category == "governance")).group_by(RedFlag.severity)).all()
    counts = {s: n for s, n in sev}
    top = max(counts, key=lambda s: SEVERITY_RANK[s]) if counts else None
    return {"latest_fiscal_year": latest, "flag_counts": counts, "top_severity": top,
            "documents": db.scalar(select(func.count(Document.id)).where(Document.company_id == company_id)),
            "investigations": db.scalar(select(func.count(Investigation.id)).where(
                Investigation.company_id == company_id))}


def get_company(db: Session, company_id: int) -> dict | None:
    c = db.get(Company, company_id)
    return company_to_dict(c, summary_stats(db, c.id)) if c else None
