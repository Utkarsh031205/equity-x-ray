from __future__ import annotations

import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import assistant, runner
from app.agents.graph import INVESTIGATION_TYPES
from app.agents.specialists import SPECS
from app.api.deps import read_upload
from app.core.config import get_settings
from app.database.models import ApiUsageLog, Company, Investigation, InvestigationAgent, InvestigationFinding
from app.database.session import get_db
from app.document_intelligence.extraction import ocr_available
from app.ingestion import importer, xbrl
from app.llm.gemini_client import usage_summary

router = APIRouter(prefix="/api", tags=["investigations"])

TYPE_LABELS = {"full": "Full forensic investigation", "financial_health": "Financial health",
               "forensic": "Accounting red flags", "governance": "Corporate governance",
               "documents": "Annual report review", "peer": "Peer comparison"}
AGENT_TITLES = {"orchestrator": "Lead Research Orchestrator", "synthesis": "Final Research Synthesis",
                **{k: v.title for k, v in SPECS.items()}}


class InvestigationIn(BaseModel):
    company_id: int
    investigation_type: str = "full"
    question: str | None = Field(None, max_length=2000)
    consolidation: str = "consolidated"


@router.get("/investigations/types")
def types():
    return {"types": [{"code": t, "label": TYPE_LABELS[t]} for t in INVESTIGATION_TYPES]}


@router.post("/investigations")
def start(req: InvestigationIn, db: Session = Depends(get_db)):
    if db.get(Company, req.company_id) is None:
        raise HTTPException(404, "Company not found")
    if req.consolidation not in ("consolidated", "standalone"):
        raise HTTPException(422, "consolidation must be consolidated|standalone")
    try:
        inv_id = runner.create_investigation(req.company_id, req.investigation_type, req.question, req.consolidation)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    runner.submit(inv_id)
    return {"id": inv_id, "status": "queued"}


@router.get("/investigations")
def history(company_id: int | None = None, db: Session = Depends(get_db)):
    q = select(Investigation, Company).join(Company)
    if company_id:
        q = q.where(Investigation.company_id == company_id)
    rows = db.execute(q.order_by(Investigation.created_at.desc()).limit(200)).all()
    out = []
    for inv, c in rows:
        n = db.scalar(select(func.count(InvestigationFinding.id)).where(InvestigationFinding.investigation_id == inv.id))
        out.append({"id": inv.id, "company_id": c.id, "company_name": c.name, "symbol": c.nse_symbol,
                    "is_sample": c.is_sample, "type": inv.investigation_type, "question": inv.question,
                    "status": inv.status, "created_at": inv.created_at.isoformat(),
                    "completed_at": inv.completed_at.isoformat() if inv.completed_at else None,
                    "llm_calls": inv.llm_calls, "input_tokens": inv.input_tokens, "output_tokens": inv.output_tokens,
                    "findings": n, "model": inv.model})
    return {"investigations": out}


@router.get("/investigations/{inv_id}")
def detail(inv_id: str, db: Session = Depends(get_db)):
    inv = db.get(Investigation, inv_id)
    if inv is None:
        raise HTTPException(404, "Investigation not found")
    c = db.get(Company, inv.company_id)
    agents = db.scalars(select(InvestigationAgent).where(InvestigationAgent.investigation_id == inv_id)
                        .order_by(InvestigationAgent.sequence)).all()
    live = db.execute(select(func.count(ApiUsageLog.id), func.coalesce(func.sum(ApiUsageLog.input_tokens), 0),
                             func.coalesce(func.sum(ApiUsageLog.output_tokens), 0))
                      .where(ApiUsageLog.investigation_id == inv_id, ApiUsageLog.request_kind == "generate",
                             ApiUsageLog.status == "success")).one()
    findings = db.scalars(select(InvestigationFinding).where(InvestigationFinding.investigation_id == inv_id)).all()
    return {
        "id": inv.id, "status": inv.status, "error": inv.error, "type": inv.investigation_type,
        "type_label": TYPE_LABELS.get(inv.investigation_type), "question": inv.question,
        "consolidation": inv.consolidation, "model": inv.model, "prompt_version": inv.prompt_version,
        "created_at": inv.created_at.isoformat(), "started_at": inv.started_at and inv.started_at.isoformat(),
        "completed_at": inv.completed_at and inv.completed_at.isoformat(),
        "company": {"id": c.id, "name": c.name, "symbol": c.nse_symbol, "is_sample": c.is_sample},
        "plan": inv.plan,
        "usage": {"llm_calls": int(live[0]), "input_tokens": int(live[1]), "output_tokens": int(live[2])},
        "agents": [{"name": a.agent_name, "title": AGENT_TITLES.get(a.agent_name, a.agent_name), "status": a.status,
                    "stage": a.stage, "llm_status": a.llm_status, "cache_hit": a.cache_hit, "iterations": a.iterations,
                    "tools_called": a.tools_called, "error": a.error,
                    "started_at": a.started_at and a.started_at.isoformat(),
                    "completed_at": a.completed_at and a.completed_at.isoformat(), "output": a.output}
                   for a in agents],
        "findings": [{"id": f.id, "agent": f.agent_name, "title": f.title, "severity": f.severity,
                      "statement": f.statement, "basis": f.basis, "evidence_refs": f.evidence_refs}
                     for f in findings],
        "report": inv.report,
    }


@router.post("/investigations/{inv_id}/resume")
def resume(inv_id: str):
    try:
        runner.resume_investigation(inv_id)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return {"id": inv_id, "status": "queued"}


@router.get("/investigations/{inv_id}/report.pdf")
def report_pdf(inv_id: str, db: Session = Depends(get_db)):
    inv = db.get(Investigation, inv_id)
    if inv is None or not inv.report:
        raise HTTPException(404, "Report not available yet")
    from app.services.report_service import render_pdf
    pdf = render_pdf(inv.report)
    name = re.sub(r"[^A-Za-z0-9]+", "-", inv.report["company_overview"]["name"]).strip("-")
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="EquityX-Ray-{name}-{inv_id[:8]}.pdf"'})


# ------------------------------------------------------------------------------------------- assistant
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = Field(None, max_length=36)
    company_id: int | None = None
    investigation_id: str | None = Field(None, max_length=36)


@router.post("/assistant/chat")
def chat(req: ChatIn, db: Session = Depends(get_db)):
    return assistant.chat(db, req.message, req.session_id, req.company_id, req.investigation_id)


@router.get("/assistant/sessions/{session_id}")
def session(session_id: str, db: Session = Depends(get_db)):
    return {"session_id": session_id, "messages": assistant.session_messages(db, session_id)}


# ------------------------------------------------------------------------------------------- imports & admin
@router.get("/imports/template.csv", response_class=PlainTextResponse)
def template():
    return PlainTextResponse(importer.template_csv(), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="equityxray-import-template.csv"'})


@router.post("/imports/financials")
async def import_financials(file: UploadFile = File(...), source_name: str = Form(...),
                            license_note: str | None = Form(None), db: Session = Depends(get_db)):
    data = await read_upload(file)
    name = (file.filename or "").lower()
    try:
        rows = importer.parse_json(data) if name.endswith(".json") else importer.parse_csv(data)
        return importer.import_rows(db, rows, source_name=source_name[:255],
                                    source_type="json_import" if name.endswith(".json") else "csv_import",
                                    license_note=license_note)
    except importer.ImportErrorReport as e:
        db.rollback()
        raise HTTPException(422, {"message": "Import rejected; nothing was saved.", "errors": e.errors[:50]}) from e
    except (ValueError, UnicodeDecodeError) as e:
        db.rollback()
        raise HTTPException(422, str(e)) from e


@router.post("/imports/xbrl")
async def import_xbrl(file: UploadFile = File(...), symbol: str | None = Form(None),
                      source_reference: str | None = Form(None), db: Session = Depends(get_db)):
    data = await read_upload(file)
    try:
        parsed = xbrl.parse_xbrl(data)
        res = importer.import_rows(db, xbrl.to_rows(parsed, symbol, source_reference or file.filename),
                                   source_name=f"XBRL: {file.filename}", source_type="xbrl")
    except importer.ImportErrorReport as e:
        db.rollback()
        raise HTTPException(422, {"message": "Import rejected", "errors": e.errors[:50]}) from e
    except Exception as e:
        db.rollback()
        raise HTTPException(422, f"Could not parse XBRL: {e}") from e
    return {**res, "parsed": {k: parsed[k] for k in ("period_end", "period_type", "consolidation", "metrics",
                                                     "unmapped_elements")}}


@router.get("/usage")
def usage(days: int = 14):
    return usage_summary(days=min(max(days, 1), 90))


@router.get("/settings")
def settings():
    s = get_settings()
    return {"gemini_configured": s.gemini_configured, "model": s.gemini_model,
            "embedding_model": s.gemini_embedding_model, "embedding_dim": s.embedding_dim,
            "thinking_budget": s.gemini_thinking_budget, "temperature": s.gemini_temperature,
            "limits": {"requests_per_minute": s.llm_requests_per_minute,
                       "daily_request_budget": s.llm_daily_request_budget, "max_concurrency": s.llm_max_concurrency,
                       "max_retries": s.llm_max_retries, "timeout_seconds": s.gemini_timeout_seconds,
                       "embedding_requests_per_minute": s.embedding_requests_per_minute,
                       "embedding_daily_request_budget": s.embedding_daily_request_budget},
            "agents": {"max_iterations": s.agent_max_iterations, "assistant_max_iterations": s.assistant_max_iterations,
                       "prompt_version": s.prompt_version},
            "uploads": {"max_upload_mb": s.max_upload_mb, "max_pdf_pages": s.max_pdf_pages},
            "ocr_available": ocr_available(), "app_env": s.app_env,
            "auth_enabled": bool(s.api_access_token)}
