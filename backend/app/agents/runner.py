"""Background execution, persistence and resume for investigations."""
from __future__ import annotations

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager

from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import select

from app.agents.graph import INVESTIGATION_TYPES, build_graph
from app.core.config import get_settings
from app.core.logging import get_logger
from app.database.models import Investigation, InvestigationAgent
from app.database.session import SessionLocal

log = get_logger(__name__)
# One worker: investigations queue behind each other, matching the single-concurrent-LLM-request design.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="investigation")
_futures: dict[str, Future] = {}
_setup_lock = threading.Lock()
_setup_done = False
RECURSION_LIMIT = 40


def _conn_string() -> str:
    return get_settings().database_url.replace("postgresql+psycopg://", "postgresql://")


@contextmanager
def checkpointer():
    global _setup_done
    with PostgresSaver.from_conn_string(_conn_string()) as saver:
        with _setup_lock:
            if not _setup_done:
                saver.setup()
                _setup_done = True
        yield saver


def create_investigation(company_id: int, investigation_type: str, question: str | None,
                         consolidation: str = "consolidated") -> str:
    if investigation_type not in INVESTIGATION_TYPES:
        raise ValueError(f"investigation_type must be one of {INVESTIGATION_TYPES}")
    s = get_settings()
    db = SessionLocal()
    try:
        from app.services.financial_service import available_consolidations
        bases = available_consolidations(db, company_id)
        if bases and consolidation not in bases:
            raise ValueError(f"No {consolidation} statements for this company; available basis: {', '.join(bases)}.")
        inv = Investigation(company_id=company_id, investigation_type=investigation_type,
                            question=(question or "").strip()[:2000] or None, consolidation=consolidation,
                            status="queued", model=s.gemini_model, prompt_version=s.prompt_version)
        db.add(inv)
        db.flush()
        db.add(InvestigationAgent(investigation_id=inv.id, agent_name="orchestrator", sequence=0, status="pending",
                                  stage="Waiting to plan"))
        db.add(InvestigationAgent(investigation_id=inv.id, agent_name="synthesis", sequence=99, status="pending",
                                  stage="Waiting for specialists"))
        db.commit()
        return inv.id
    finally:
        db.close()


def run_investigation(inv_id: str, resume: bool = False) -> None:
    """Synchronous execution (used by the background worker and tests)."""
    db = SessionLocal()
    inv = db.get(Investigation, inv_id)
    initial = {"investigation_id": inv.id, "company_id": inv.company_id,
               "investigation_type": inv.investigation_type, "question": inv.question or "",
               "consolidation": inv.consolidation}
    db.close()
    config = {"configurable": {"thread_id": inv_id}, "recursion_limit": RECURSION_LIMIT}
    try:
        with checkpointer() as saver:
            graph = build_graph().compile(checkpointer=saver)
            snapshot = graph.get_state(config)
            if resume and snapshot and snapshot.next:
                log.info("Resuming investigation %s at %s", inv_id, snapshot.next)
                graph.invoke(None, config)
            else:
                graph.invoke(initial, config)
    except Exception as e:
        log.exception("Investigation %s failed", inv_id)
        db = SessionLocal()
        try:
            inv = db.get(Investigation, inv_id)
            inv.status, inv.error = "failed", f"{type(e).__name__}: {e}"[:2000]
            db.commit()
        finally:
            db.close()


def submit(inv_id: str, resume: bool = False) -> None:
    _futures[inv_id] = _executor.submit(run_investigation, inv_id, resume)


def resume_investigation(inv_id: str) -> None:
    db = SessionLocal()
    try:
        inv = db.get(Investigation, inv_id)
        if inv is None:
            raise ValueError("investigation not found")
        if inv.status not in ("interrupted", "failed"):
            raise ValueError(f"only interrupted or failed investigations can be resumed (status: {inv.status})")
        inv.status, inv.error = "queued", None
        for a in db.scalars(select(InvestigationAgent).where(InvestigationAgent.investigation_id == inv_id,
                                                             InvestigationAgent.status.in_(("running", "failed")))):
            a.status, a.stage = "pending", "Waiting to resume"
        db.commit()
    finally:
        db.close()
    submit(inv_id, resume=True)


def mark_interrupted_on_startup() -> int:
    """Anything 'running' or 'queued' when the process starts was interrupted by a restart."""
    db = SessionLocal()
    try:
        rows = db.scalars(select(Investigation).where(Investigation.status.in_(("running", "queued")))).all()
        for inv in rows:
            if inv.id in _futures:
                continue
            inv.status, inv.error = "interrupted", "Server restarted while this investigation was running."
            for a in db.scalars(select(InvestigationAgent).where(InvestigationAgent.investigation_id == inv.id,
                                                                 InvestigationAgent.status == "running")):
                a.status, a.stage = "pending", "Interrupted"
        db.commit()
        return len(rows)
    finally:
        db.close()
