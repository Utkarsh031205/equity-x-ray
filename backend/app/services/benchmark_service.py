"""Industry benchmarking on a common reporting period and consolidation basis."""
from __future__ import annotations

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Company, FinancialRatio, IndustryGroup, PeerRelationship, RedFlag
from app.financial_engine.calculator import DEFS

BENCHMARK_METRICS = ["revenue_growth", "ebitda_margin", "net_profit_margin", "roce", "roe", "debt_to_equity",
                     "interest_coverage", "ocf_to_net_profit", "receivables_growth", "inventory_turnover", "dso"]
# direction used for percentile colouring: +1 higher is better, -1 lower is better
DIRECTION = {"revenue_growth": 1, "ebitda_margin": 1, "net_profit_margin": 1, "roce": 1, "roe": 1,
             "debt_to_equity": -1, "interest_coverage": 1, "ocf_to_net_profit": 1, "receivables_growth": -1,
             "inventory_turnover": 1, "dso": -1}


def peers_of(db: Session, company_id: int) -> list[Company]:
    ids = db.scalars(select(PeerRelationship.peer_company_id).where(PeerRelationship.company_id == company_id)).all()
    return db.scalars(select(Company).where(Company.id.in_(ids)).order_by(Company.name)).all() if ids else []


def compare(db: Session, company_ids: list[int], metrics: list[str] | None = None,
            consolidation: str = "consolidated", focus_company_id: int | None = None) -> dict:
    metrics = [m for m in (metrics or BENCHMARK_METRICS) if m in DEFS]
    companies = db.scalars(select(Company).where(Company.id.in_(company_ids))).all()
    groups = {c.industry_group_id for c in companies}
    warnings = []
    if len(groups) > 1:
        warnings.append("Companies span different industry groups; ratios such as margins, inventory turnover and "
                        "leverage are structurally different across industries and should not be compared directly.")
    models = {c.industry_group.statement_model for c in companies if c.industry_group}
    if len(models) > 1:
        warnings.append("Mixed statement models (e.g. banking vs industrial): industrial ratios are not applicable "
                        "to lenders and are excluded for them.")
    rows = db.scalars(select(FinancialRatio).where(FinancialRatio.company_id.in_(company_ids),
                                                   FinancialRatio.consolidation == consolidation,
                                                   FinancialRatio.ratio_code.in_(metrics))).all()
    years_by_company: dict[int, set[int]] = {c.id: set() for c in companies}
    for r in rows:
        years_by_company[r.company_id].add(r.fiscal_year)
    common = set.intersection(*years_by_company.values()) if years_by_company and all(years_by_company.values()) else set()
    fy = max(common) if common else None
    if fy is None:
        warnings.append("No common reporting period across the selected companies for this consolidation basis.")
    latest = {c.id: max(years_by_company[c.id]) if years_by_company[c.id] else None for c in companies}
    if fy is not None and any(v != fy for v in latest.values()):
        warnings.append(f"Comparison uses FY{fy}, the latest year reported by every company; some have later data.")

    table = []
    for m in metrics:
        vals = {}
        for c in companies:
            r = next((x for x in rows if x.company_id == c.id and x.ratio_code == m and x.fiscal_year == fy), None)
            vals[c.id] = {"value": r.value if r else None, "status": r.status if r else "insufficient_data",
                          "note": r.note if r else None}
        usable = [v["value"] for v in vals.values() if v["value"] is not None and v["status"] in ("valid", "approximate")]
        med = float(np.median(usable)) if usable else None
        for cid, v in vals.items():
            if v["value"] is None or len(usable) < 2 or v["status"] not in ("valid", "approximate"):
                v["percentile"] = None
                continue
            # share of the other companies this one beats, in the metric's "good" direction
            higher_better = DIRECTION.get(m, 1) > 0
            beats = sum(1 for u in usable if (u < v["value"] if higher_better else u > v["value"]))
            v["percentile"] = round(100 * beats / (len(usable) - 1), 0)
        d = DEFS[m]
        table.append({"metric": m, "label": d.label, "unit": d.unit, "formula": d.formula,
                      "direction": "higher_better" if DIRECTION.get(m, 1) > 0 else "lower_better",
                      "median": med, "values": {str(k): v for k, v in vals.items()}})

    series = {}
    for m in metrics:
        series[m] = {str(c.id): {f"FY{r.fiscal_year}": r.value for r in rows
                                 if r.company_id == c.id and r.ratio_code == m}
                     for c in companies}
    peer_flags = []
    if focus_company_id:
        peer_flags = [{"id": f.id, "title": f.title, "severity": f.severity, "metric": f.metric,
                       "methodology": f.methodology, "fiscal_year": f.fiscal_year}
                      for f in db.scalars(select(RedFlag).where(RedFlag.company_id == focus_company_id,
                                                                RedFlag.category == "peer"))]
    return {"fiscal_year": fy, "consolidation": consolidation, "warnings": warnings,
            "companies": [{"id": c.id, "name": c.name, "symbol": c.nse_symbol, "is_sample": c.is_sample,
                           "industry_group": c.industry_group.name if c.industry_group else None,
                           "latest_fiscal_year": latest[c.id]} for c in companies],
            "table": table, "series": series, "peer_flags": peer_flags}


def compare_with_peers(db: Session, company_id: int, metrics: list[str] | None = None,
                       consolidation: str = "consolidated") -> dict:
    ids = [company_id] + [p.id for p in peers_of(db, company_id)]
    return compare(db, ids, metrics, consolidation, focus_company_id=company_id)


def industry_groups(db: Session) -> list[dict]:
    out = []
    for g in db.scalars(select(IndustryGroup).order_by(IndustryGroup.name)):
        out.append({"id": g.id, "code": g.code, "name": g.name, "sector": g.sector,
                    "statement_model": g.statement_model,
                    "companies": [{"id": c.id, "name": c.name, "symbol": c.nse_symbol, "is_sample": c.is_sample}
                                  for c in sorted(g.companies, key=lambda c: c.name)]})
    return out
