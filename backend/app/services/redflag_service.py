"""Runs the hybrid detection engine over the database and persists red flags."""
from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.anomaly_detection.engine import DETECTION_VERSION, detect_universe
from app.anomaly_detection.findings import DISCLAIMER, SEVERITY_RANK, Finding
from app.database.models import Company, RedFlag
from app.financial_engine.calculator import ANALYSIS_VERSION, Calculator
from app.services.financial_service import load_financials
from app.services.governance_service import governance_findings

VERSION = f"{DETECTION_VERSION}+{ANALYSIS_VERSION}"


def _row(company: Company, f: Finding) -> RedFlag:
    return RedFlag(company_id=company.id, category=f.category, rule_code=f.rule_code, title=f.title,
                   severity=f.severity, metric=f.metric, current_value=f.current_value, unit=f.unit,
                   historical_comparison=f.historical_comparison, methodology=f.methodology, evidence=f.evidence,
                   fiscal_year=f.fiscal_year, period_end=f.period_end, consolidation=f.consolidation,
                   source_reference=f.source_reference, potential_explanations=f.potential_explanations,
                   recommended_investigation=f.recommended_investigation, analysis_version=VERSION,
                   is_sample=company.is_sample)


def run_detection(db: Session, consolidation: str = "consolidated") -> dict:
    """Detection needs the whole universe (Isolation Forest, peer groups), so it runs for all companies."""
    companies = db.scalars(select(Company)).all()
    calcs, groups, names = {}, {}, {}
    for c in companies:
        fin = load_financials(db, c.id, consolidation)
        if not fin.years:
            continue
        calcs[c.id] = Calculator(fin)
        groups[c.id] = c.industry_group.name if c.industry_group else None
        names[c.id] = c.name
    # Real and sample companies are separate universes: ML baselines and peer groups never mix them.
    results, meta = {}, {"ml": {}, "peer": {}}
    for sample in (True, False):
        ids = [c.id for c in companies if c.is_sample == sample and c.id in calcs]
        if not ids:
            continue
        r, m = detect_universe({i: calcs[i] for i in ids}, {i: groups[i] for i in ids}, {i: names[i] for i in ids})
        results.update(r)
        meta["ml"]["sample" if sample else "real"] = m["ml"]
        meta["peer"].update(m["peer"])
    by_id = {c.id: c for c in companies}
    total = 0
    for c in companies:
        db.execute(delete(RedFlag).where(RedFlag.company_id == c.id))
        findings = results.get(c.id, []) + governance_findings(db, c.id)
        for f in findings:
            db.add(_row(by_id[c.id], f))
        total += len(findings)
    db.flush()
    return {"companies": len(companies), "findings": total, "version": VERSION, "ml": meta["ml"]}


METHOD_LABEL = {"financial": "Rule-based", "statistical": "Statistical", "ml": "Machine learning",
                "peer": "Peer comparison", "governance": "Governance rule", "data_quality": "Data validation"}

RISK_AREA = [  # (prefix of rule_code or metric, area)
    ("profit_up_ocf_down", "Cash quality"), ("low_cumulative_cash", "Cash quality"), ("zscore_ocf", "Cash quality"),
    ("zscore_accruals", "Cash quality"), ("trend_ocf", "Cash quality"), ("peer_ocf", "Cash quality"),
    ("receivables", "Working capital"), ("inventory", "Working capital"), ("zscore_dso", "Working capital"),
    ("zscore_dio", "Working capital"), ("trend_dso", "Working capital"), ("peer_dso", "Working capital"),
    ("peer_dio", "Working capital"), ("peer_receivables", "Working capital"),
    ("rapid_debt", "Leverage"), ("declining_interest", "Leverage"), ("zscore_debt", "Leverage"),
    ("zscore_interest", "Leverage"), ("trend_interest", "Leverage"), ("peer_debt", "Leverage"),
    ("deteriorating_operating", "Profitability"), ("zscore_ebitda", "Profitability"),
    ("zscore_net_profit", "Profitability"), ("trend_ebitda", "Profitability"), ("peer_ebitda", "Profitability"),
    ("peer_roce", "Profitability"), ("profit_revenue", "Earnings quality"), ("frequent_exceptional", "Earnings quality"),
    ("effective_tax", "Earnings quality"), ("rising_contingent", "Disclosures"), ("unusual_related", "Disclosures"),
    ("isolation_forest", "Multi-factor"), ("dq_", "Data quality"),
]

WHY_IT_MATTERS = {
    "Cash quality": "Profits that do not turn into operating cash are the most common precursor to earnings "
                    "restatements; cash is harder to manage than accruals.",
    "Working capital": "Receivables or inventory growing faster than sales can signal aggressive revenue recognition, "
                       "slowing demand or obsolete stock.",
    "Leverage": "Rising debt or falling interest cover reduces the buffer against an earnings shock and can force "
                "refinancing on unfavourable terms.",
    "Profitability": "Sustained margin or return erosion weakens the earnings base that valuations and debt service "
                     "depend on.",
    "Earnings quality": "Profit driven by items below operating profit (tax, other income, exceptional items) is less "
                        "repeatable than operating earnings.",
    "Disclosures": "Off-balance-sheet exposures and related-party dealings can transfer value away from minority "
                   "shareholders or crystallise into liabilities.",
    "Governance": "Governance events often precede or accompany financial reporting problems; they change the "
                  "credibility of the reported numbers.",
    "Multi-factor": "The combination of this company-year's characteristics is rare across the universe; it is a prompt "
                    "to look at which specific relationships are unusual.",
    "Data quality": "If reported figures do not reconcile, every ratio built on them is unreliable until verified.",
}


def risk_area(r: RedFlag) -> str:
    if r.category == "governance":
        return "Governance"
    for prefix, area in RISK_AREA:
        if r.rule_code.startswith(prefix):
            return area
    return "Other"


def baseline(r: RedFlag) -> dict | None:
    """Comparison baseline the finding was judged against, where the detector records one."""
    h = r.historical_comparison or {}
    if "peer_median" in h:
        return {"label": "Peer median", "value": h["peer_median"]}
    if "median_prior" in h:
        return {"label": "Median of prior years", "value": h["median_prior"], "modified_z": h.get("modified_z")}
    if "percentile" in h:
        return {"label": "Anomaly percentile in universe", "value": h["percentile"]}
    if "theil_sen_slope" in h:
        return {"label": "Theil–Sen slope per year", "value": h["theil_sen_slope"], "p_value": h.get("p_value")}
    return None


def flag_to_dict(r: RedFlag) -> dict:
    return {"id": r.id, "company_id": r.company_id, "category": r.category, "rule_code": r.rule_code,
            "title": r.title, "severity": r.severity, "metric": r.metric, "current_value": r.current_value,
            "unit": r.unit, "historical_comparison": r.historical_comparison, "methodology": r.methodology,
            "evidence": r.evidence, "fiscal_year": r.fiscal_year,
            "period_end": r.period_end.isoformat() if r.period_end else None, "consolidation": r.consolidation,
            "source_reference": r.source_reference, "potential_explanations": r.potential_explanations,
            "recommended_investigation": r.recommended_investigation, "analysis_version": r.analysis_version,
            "is_sample": r.is_sample, "detected_at": r.detected_at.isoformat(), "disclaimer": DISCLAIMER,
            "method": METHOD_LABEL.get(r.category, r.category), "risk_area": risk_area(r),
            "why_it_matters": WHY_IT_MATTERS.get(risk_area(r)), "baseline": baseline(r)}


def list_flags(db: Session, company_id: int | None = None, min_severity: str | None = None,
               category: str | None = None, latest_only: bool = False, limit: int = 500) -> list[dict]:
    q = select(RedFlag)
    if company_id is not None:
        q = q.where(RedFlag.company_id == company_id)
    if category:
        q = q.where(RedFlag.category == category)
    if min_severity:
        allowed = [s for s, rank in SEVERITY_RANK.items() if rank >= SEVERITY_RANK[min_severity]]
        q = q.where(RedFlag.severity.in_(allowed))
    rows = db.scalars(q.order_by(RedFlag.fiscal_year.desc().nulls_last(), RedFlag.id).limit(5000)).all()
    if latest_only:
        latest = dict(db.execute(select(RedFlag.company_id, func.max(RedFlag.fiscal_year))
                                 .where(RedFlag.category != "governance").group_by(RedFlag.company_id)).all())
        rows = [r for r in rows if r.category == "governance" or r.fiscal_year == latest.get(r.company_id)]
    rows.sort(key=lambda r: (-(r.fiscal_year or 0), -SEVERITY_RANK[r.severity]))
    return [flag_to_dict(r) for r in rows[:limit]]
