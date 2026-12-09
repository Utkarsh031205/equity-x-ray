"""Workspace endpoints: user watchlist and red-flag detail (with linked AI interpretations)."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.anomaly_detection.findings import SEVERITY_RANK
from app.database.models import Company, Investigation, InvestigationFinding, RedFlag, WatchlistItem
from app.database.session import get_db
from app.services import company_service, redflag_service

router = APIRouter(prefix="/api", tags=["workspace"])


def _risk_summary(counts: dict[str, int]) -> str:
    if counts.get("critical"):
        return "Critical"
    if counts.get("high"):
        return "Elevated"
    if counts.get("moderate"):
        return "Watch"
    return "No significant indicators"


@router.get("/watchlist")
def watchlist(db: Session = Depends(get_db)):
    items = db.execute(select(WatchlistItem, Company).join(Company).order_by(WatchlistItem.added_at)).all()
    out = []
    for w, c in items:
        stats = company_service.summary_stats(db, c.id)
        out.append({**company_service.company_to_dict(c, stats), "note": w.note, "added_at": w.added_at.isoformat(),
                    "risk_summary": _risk_summary(stats["flag_counts"])})
    out.sort(key=lambda r: -max((SEVERITY_RANK[s] * 10 + n for s, n in r["flag_counts"].items()), default=0))
    return {"companies": out}


class WatchIn(BaseModel):
    company_id: int
    note: str | None = Field(None, max_length=500)


@router.post("/watchlist")
def watch(req: WatchIn, db: Session = Depends(get_db)):
    if db.get(Company, req.company_id) is None:
        raise HTTPException(404, "Company not found")
    item = db.scalar(select(WatchlistItem).where(WatchlistItem.company_id == req.company_id))
    if item is None:
        db.add(WatchlistItem(company_id=req.company_id, note=req.note))
        db.commit()
    return {"company_id": req.company_id, "watched": True}


@router.delete("/watchlist/{company_id}")
def unwatch(company_id: int, db: Session = Depends(get_db)):
    item = db.scalar(select(WatchlistItem).where(WatchlistItem.company_id == company_id))
    if item is not None:
        db.delete(item)
        db.commit()
    return {"company_id": company_id, "watched": False}


@router.get("/red-flags/{flag_id}")
def red_flag_detail(flag_id: int, db: Session = Depends(get_db)):
    f = db.get(RedFlag, flag_id)
    if f is None:
        raise HTTPException(404, "Red flag not found")
    c = db.get(Company, f.company_id)
    # AI interpretations: investigation findings whose evidence cites this red flag
    rows = db.execute(
        select(InvestigationFinding, Investigation).join(Investigation)
        .where(text("investigation_findings.evidence_refs @> CAST(:ref AS jsonb)").bindparams(
            ref=json.dumps([{"source": {"red_flag_id": flag_id}}])))
        .order_by(Investigation.created_at.desc()).limit(10)).all()
    interpretations = [{"investigation_id": inv.id, "agent": fi.agent_name, "title": fi.title,
                        "statement": fi.statement, "basis": fi.basis, "severity": fi.severity, "model": inv.model,
                        "created_at": inv.created_at.isoformat()} for fi, inv in rows]
    return {**redflag_service.flag_to_dict(f), "company_name": c.name, "company_symbol": c.nse_symbol,
            "interpretations": interpretations}
