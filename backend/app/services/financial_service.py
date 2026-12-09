"""Financial data persistence (Layer-1 cache) and ratio computation/persistence."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database.models import Company, DataSource, FinancialMetric, FinancialRatio, FinancialStatement
from app.financial_engine.calculator import ANALYSIS_VERSION, DEFS, Calculator
from app.financial_engine.dataset import CompanyFinancials, MetricValue, PeriodData
from app.financial_engine.metrics import METRICS
from app.financial_engine.validation import validate_period, validation_status


def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def upsert_period(db: Session, company: Company, *, fiscal_year: int, period_end: date, consolidation: str,
                  metrics: dict[str, float | None], source: DataSource, source_reference: str | None = None,
                  period_type: str = "annual", is_sample: bool = False, unit: str = "INR crore") -> dict:
    """Store one period's metrics split by statement type. Unchanged content (same hash) is skipped."""
    unknown = sorted(set(metrics) - set(METRICS))
    if unknown:
        raise ValueError(f"Unknown metric codes: {', '.join(unknown)}")
    by_type: dict[str, dict] = defaultdict(dict)
    for code, val in metrics.items():
        by_type[METRICS[code].statement_type][code] = val
    changed = 0
    for stype, vals in by_type.items():
        h = _hash({"vals": vals, "unit": unit})
        st = db.scalar(select(FinancialStatement).where(
            FinancialStatement.company_id == company.id, FinancialStatement.period_end == period_end,
            FinancialStatement.period_type == period_type, FinancialStatement.statement_type == stype,
            FinancialStatement.consolidation == consolidation))
        if st is not None and st.content_hash == h:
            continue
        if st is None:
            st = FinancialStatement(company_id=company.id, fiscal_year=fiscal_year, period_end=period_end,
                                    period_type=period_type, statement_type=stype, consolidation=consolidation)
            db.add(st)
        st.unit, st.data_source_id, st.source_reference, st.is_sample = unit, source.id, source_reference, is_sample
        st.content_hash = h
        st.metrics.clear()
        db.flush()
        for code, val in vals.items():
            st.metrics.append(FinancialMetric(metric_code=code, value=val, unit=METRICS[code].unit,
                                              source_reference=source_reference))
        changed += 1
    db.flush()
    issues = []
    if changed:
        fin = load_financials(db, company.id, consolidation, period_type)
        issues = validate_period(fin, fiscal_year)
        status = validation_status(issues)
        for st in db.scalars(select(FinancialStatement).where(
                FinancialStatement.company_id == company.id, FinancialStatement.period_end == period_end,
                FinancialStatement.consolidation == consolidation, FinancialStatement.period_type == period_type)):
            st.validation_status = status
            st.validation_notes = [i.to_dict() for i in issues]
    return {"statements_changed": changed, "validation_issues": [i.to_dict() for i in issues]}


def load_financials(db: Session, company_id: int, consolidation: str = "consolidated",
                    period_type: str = "annual") -> CompanyFinancials:
    company = db.get(Company, company_id)
    model = company.industry_group.statement_model if company and company.industry_group else "industrial"
    stmts = db.scalars(
        select(FinancialStatement)
        .options(selectinload(FinancialStatement.metrics), selectinload(FinancialStatement.data_source))
        .where(FinancialStatement.company_id == company_id, FinancialStatement.consolidation == consolidation,
               FinancialStatement.period_type == period_type)).all()
    fin = CompanyFinancials(company_id=company_id, consolidation=consolidation, statement_model=model)
    for st in stmts:
        pd_ = fin.periods.setdefault(st.fiscal_year, PeriodData(st.fiscal_year, st.period_end))
        src_name = st.data_source.name if st.data_source else "unknown source"
        for m in st.metrics:
            pd_.metrics[m.metric_code] = MetricValue(
                None if m.value is None else float(m.value), m.unit, st.id,
                f"{src_name}; {st.statement_type} statement #{st.id}"
                + (f"; {st.source_reference}" if st.source_reference else ""))
    return fin


def available_consolidations(db: Session, company_id: int) -> list[str]:
    rows = db.scalars(select(FinancialStatement.consolidation).where(
        FinancialStatement.company_id == company_id).distinct()).all()
    return sorted(rows)  # 'consolidated' sorts first


def compute_and_store_ratios(db: Session, company_id: int, consolidation: str = "consolidated") -> dict:
    fin = load_financials(db, company_id, consolidation)
    calc = Calculator(fin)
    existing = {(r.period_end, r.ratio_code): r for r in db.scalars(select(FinancialRatio).where(
        FinancialRatio.company_id == company_id, FinancialRatio.consolidation == consolidation))}
    written = skipped = 0
    for res in calc.compute_all():
        if res.period_end is None:
            continue
        ih = _hash({"inputs": res.inputs, "status": res.status, "v": ANALYSIS_VERSION})
        row = existing.get((res.period_end, res.code))
        if row is not None and row.inputs_hash == ih and row.analysis_version == ANALYSIS_VERSION:
            skipped += 1
            continue
        if row is None:
            row = FinancialRatio(company_id=company_id, period_end=res.period_end, consolidation=consolidation,
                                 ratio_code=res.code)
            db.add(row)
        row.fiscal_year, row.value, row.unit, row.formula = res.fiscal_year, res.value, res.unit, res.formula
        row.inputs, row.status, row.note = res.inputs, res.status, res.note
        row.analysis_version, row.inputs_hash = ANALYSIS_VERSION, ih
        written += 1
    db.flush()
    return {"written": written, "unchanged": skipped}


def statements_view(db: Session, company_id: int, consolidation: str) -> dict:
    """Statements pivoted for display: {statement_type: {metric: {FY: value}}} plus provenance."""
    fin = load_financials(db, company_id, consolidation)
    stmts = db.scalars(select(FinancialStatement).options(selectinload(FinancialStatement.data_source)).where(
        FinancialStatement.company_id == company_id, FinancialStatement.consolidation == consolidation,
        FinancialStatement.period_type == "annual")).all()
    out: dict = {"years": fin.years, "consolidation": consolidation, "unit": "INR crore", "statements": {},
                 "provenance": {}}
    for code, mdef in METRICS.items():
        row = {f"FY{fy}": fin.value(code, fy) for fy in fin.years}
        if all(v is None for v in row.values()):
            continue
        out["statements"].setdefault(mdef.statement_type, []).append(
            {"code": code, "label": mdef.label, "unit": mdef.unit, "values": row})
    for st in stmts:
        out["provenance"].setdefault(f"FY{st.fiscal_year}", {})[st.statement_type] = {
            "statement_id": st.id, "source": st.data_source.name if st.data_source else None,
            "source_type": st.data_source.source_type if st.data_source else None,
            "source_reference": st.source_reference, "validation_status": st.validation_status,
            "validation_notes": st.validation_notes, "is_sample": st.is_sample,
            "extracted_at": st.extracted_at.isoformat()}
    return out


def ratios_view(db: Session, company_id: int, consolidation: str) -> dict:
    rows = db.scalars(select(FinancialRatio).where(
        FinancialRatio.company_id == company_id, FinancialRatio.consolidation == consolidation)
        .order_by(FinancialRatio.fiscal_year)).all()
    by_code: dict[str, dict] = {}
    for r in rows:
        d = DEFS.get(r.ratio_code)
        entry = by_code.setdefault(r.ratio_code, {
            "code": r.ratio_code, "label": d.label if d else r.ratio_code, "group": d.group if d else None,
            "unit": r.unit, "formula": r.formula, "series": []})
        entry["series"].append({"fiscal_year": r.fiscal_year, "period_end": r.period_end.isoformat(),
                                "value": r.value, "status": r.status, "note": r.note, "inputs": r.inputs})
    return {"consolidation": consolidation, "analysis_version": ANALYSIS_VERSION, "ratios": list(by_code.values())}
