"""Cross-company analytics: red flags, methodology, benchmarking, governance overview, events, dashboard."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.anomaly_detection.findings import DISCLAIMER, SEVERITY_RANK
from app.anomaly_detection.thresholds import T
from app.database.models import (
    Company,
    CorporateEvent,
    Document,
    FinancialStatement,
    GovernanceRecord,
    Investigation,
    RedFlag,
    WatchlistItem,
)
from app.database.session import get_db
from app.financial_engine.calculator import ANALYSIS_VERSION, DEFS, RATIO_GROUPS
from app.financial_engine.metrics import METRICS
from app.llm.gemini_client import usage_summary
from app.services import benchmark_service, events_service, redflag_service
from app.services.governance_service import GOV_THRESHOLDS

router = APIRouter(prefix="/api", tags=["analysis"])


@router.get("/red-flags")
def red_flags(min_severity: str | None = None, category: str | None = None, latest_only: bool = True,
              company_id: int | None = None, db: Session = Depends(get_db)):
    flags = redflag_service.list_flags(db, company_id=company_id, min_severity=min_severity, category=category,
                                       latest_only=latest_only, limit=1000)
    names = {c.id: (c.name, c.nse_symbol) for c in db.scalars(select(Company))}
    for f in flags:
        f["company_name"], f["company_symbol"] = names.get(f["company_id"], (None, None))
    return {"red_flags": flags, "disclaimer": DISCLAIMER}


@router.post("/red-flags/recompute")
def recompute(db: Session = Depends(get_db)):
    res = redflag_service.run_detection(db)
    db.commit()
    return res


@router.get("/methodology")
def methodology():
    return {"analysis_version": ANALYSIS_VERSION, "disclaimer": DISCLAIMER,
            "metrics": [{"code": m.code, "label": m.label, "statement_type": m.statement_type, "unit": m.unit,
                         "description": m.description} for m in METRICS.values()],
            "ratios": [{"code": d.code, "label": d.label, "unit": d.unit, "formula": d.formula, "group": d.group,
                        "group_label": RATIO_GROUPS[d.group], "not_applicable_for": list(d.not_applicable_for)}
                       for d in DEFS.values()],
            "thresholds": [{"key": k, "value": v.value, "kind": v.kind, "rationale": v.rationale}
                           for k, v in T.items()],
            "governance_thresholds": [{"key": k, "value": v[0], "rationale": v[1]} for k, v in GOV_THRESHOLDS.items()]}


@router.get("/industry-groups")
def industry_groups(db: Session = Depends(get_db)):
    return {"groups": benchmark_service.industry_groups(db)}


class BenchmarkRequest(BaseModel):
    company_ids: list[int] = Field(min_length=2, max_length=12)
    metrics: list[str] | None = None
    consolidation: str = "consolidated"


@router.post("/benchmark")
def benchmark(req: BenchmarkRequest, db: Session = Depends(get_db)):
    return benchmark_service.compare(db, req.company_ids, req.metrics, req.consolidation)


@router.get("/governance/overview")
def governance_overview(db: Session = Depends(get_db)):
    out = []
    for c in db.scalars(select(Company).order_by(Company.name)):
        flags = db.scalars(select(RedFlag).where(RedFlag.company_id == c.id, RedFlag.category == "governance")).all()
        pledge = db.scalar(select(GovernanceRecord).where(GovernanceRecord.company_id == c.id,
                                                          GovernanceRecord.record_type == "promoter_pledge")
                           .order_by(GovernanceRecord.event_date.desc()).limit(1))
        holding = db.scalars(select(GovernanceRecord).where(GovernanceRecord.company_id == c.id,
                                                            GovernanceRecord.record_type == "promoter_holding")
                             .order_by(GovernanceRecord.event_date.desc()).limit(4)).all()
        events = db.scalar(select(func.count(GovernanceRecord.id)).where(
            GovernanceRecord.company_id == c.id,
            GovernanceRecord.record_type.notin_(("promoter_holding", "promoter_pledge"))))
        out.append({"company_id": c.id, "name": c.name, "symbol": c.nse_symbol, "is_sample": c.is_sample,
                    "industry_group": c.industry_group.name if c.industry_group else None,
                    "latest_pledge_pct": pledge.value if pledge else None,
                    "promoter_holding": holding[0].value if holding else None,
                    "promoter_holding_change_3y": (holding[0].value - holding[-1].value) if len(holding) > 1 else None,
                    "governance_events": events,
                    "flags": [{"title": f.title, "severity": f.severity} for f in
                              sorted(flags, key=lambda f: -SEVERITY_RANK[f.severity])],
                    "top_severity": max((f.severity for f in flags), key=lambda s: SEVERITY_RANK[s], default=None)})
    return {"companies": out}


@router.get("/events")
def events(company_id: int | None = None, event_type: str | None = None, db: Session = Depends(get_db)):
    return {"events": events_service.list_events(db, company_id, event_type), "types": events_service.EVENT_TYPES}


class EventIn(BaseModel):
    company_id: int
    event_type: str
    event_date: date
    title: str = Field(min_length=3, max_length=500)
    summary: str | None = Field(None, max_length=5000)
    source_url: str | None = Field(None, max_length=1000)
    source_reference: str | None = Field(None, max_length=1000)


@router.post("/events")
def add_event(ev: EventIn, db: Session = Depends(get_db)):
    if db.get(Company, ev.company_id) is None:
        raise HTTPException(404, "Company not found")
    if ev.source_url and not ev.source_url.startswith(("http://", "https://")):
        raise HTTPException(422, "source_url must be an http(s) URL")
    try:
        e = events_service.add_event(db, **ev.model_dump())
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    db.commit()
    return events_service.event_to_dict(e)


@router.delete("/events/{event_id}")
def delete_event(event_id: int, db: Session = Depends(get_db)):
    e = db.get(CorporateEvent, event_id)
    if e is None:
        raise HTTPException(404, "Event not found")
    if e.is_sample:
        raise HTTPException(403, "Curated sample events cannot be deleted.")
    db.delete(e)
    db.commit()
    return {"deleted": event_id}


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db)):
    flags = redflag_service.list_flags(db, latest_only=True, min_severity="moderate", limit=1000)
    names = {c.id: (c.name, c.nse_symbol, c.is_sample) for c in db.scalars(select(Company))}
    by_sev: dict[str, int] = {}
    by_company: dict[int, dict] = {}
    for f in flags:
        by_sev[f["severity"]] = by_sev.get(f["severity"], 0) + 1
        b = by_company.setdefault(f["company_id"], {"company_id": f["company_id"], "name": names[f["company_id"]][0],
                                                    "symbol": names[f["company_id"]][1],
                                                    "is_sample": names[f["company_id"]][2], "counts": {}, "score": 0})
        b["counts"][f["severity"]] = b["counts"].get(f["severity"], 0) + 1
        b["score"] += {"moderate": 1, "high": 3, "critical": 9}.get(f["severity"], 0)
    watch = sorted(by_company.values(), key=lambda b: -b["score"])[:8]
    top = sorted(flags, key=lambda f: -SEVERITY_RANK[f["severity"]])[:10]
    for f in top:
        f["company_name"], f["company_symbol"] = names[f["company_id"]][0], names[f["company_id"]][1]
    invs = db.execute(select(Investigation, Company).join(Company).order_by(Investigation.created_at.desc())
                      .limit(6)).all()
    usage = usage_summary(days=7)
    latest_fy = dict(db.execute(select(FinancialStatement.company_id, func.max(FinancialStatement.fiscal_year))
                                .group_by(FinancialStatement.company_id)).all())
    for w in watch:
        w["latest_fiscal_year"] = latest_fy.get(w["company_id"])
    docs = db.execute(select(Document, Company).outerjoin(Company).order_by(Document.uploaded_at.desc()).limit(5)).all()
    watched = set(db.scalars(select(WatchlistItem.company_id)))
    return {
        "counts": {"companies": db.scalar(select(func.count(Company.id))),
                   "sample_companies": db.scalar(select(func.count(Company.id)).where(Company.is_sample)),
                   "documents": db.scalar(select(func.count(Document.id))),
                   "investigations": db.scalar(select(func.count(Investigation.id))),
                   "investigations_completed": db.scalar(select(func.count(Investigation.id)).where(
                       Investigation.status.in_(("completed", "partial")))),
                   "flags_by_severity": by_sev},
        "watchlist": watch, "attention": watch, "top_flags": top, "watched_ids": sorted(watched),
        "recent_documents": [{"id": d.id, "filename": d.original_filename, "company_id": d.company_id,
                              "company_name": c.name if c else None, "doc_type": d.doc_type,
                              "fiscal_year": d.fiscal_year, "status": d.status, "is_sample": d.is_sample,
                              "uploaded_at": d.uploaded_at.isoformat()} for d, c in docs],
        "recent_investigations": [{"id": i.id, "company_id": c.id, "company_name": c.name, "status": i.status,
                                   "type": i.investigation_type, "question": i.question,
                                   "created_at": i.created_at.isoformat()} for i, c in invs],
        "usage": {"configured": usage["configured"], "model": usage["model"], "today": usage["today"],
                  "limits": usage["limits"]},
        "disclaimer": DISCLAIMER,
    }
