"""LangGraph investigation workflow.

    plan ──▶ dispatch ──┬─▶ <specialist A> ──┐
                        ├─▶ <specialist B> ──┼──▶ synthesize ──▶ finalize
                        └─▶ <specialist C> ──┘

Controlled transitions: the dispatcher fans out to each planned specialist exactly once; specialists run in parallel
(LLM concurrency capped by LLM_MAX_CONCURRENCY) and cannot call each other. State is checkpointed in Postgres after every node (thread_id = investigation id) so interrupted
investigations resume from the last completed node.
"""
from __future__ import annotations

import hashlib
import json
import operator
from datetime import UTC, datetime
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, select

from app.agents import prompts
from app.agents.schemas import InvestigationPlan, SynthesisOutput
from app.agents.specialists import (
    FALLBACK_NOTE,
    SPECS,
    cache_get,
    cache_put,
    run_specialist,
    update_agent,
    validate_output,
)
from app.anomaly_detection.findings import DISCLAIMER, SEVERITY_RANK
from app.core.config import get_settings
from app.core.logging import get_logger
from app.database.models import (
    ApiUsageLog,
    Company,
    Document,
    FinancialStatement,
    GovernanceRecord,
    Investigation,
    InvestigationAgent,
    PeerRelationship,
)
from app.database.session import SessionLocal
from app.llm.gemini_client import LLMUnavailable, get_llm
from app.services.report_service import build_report

log = get_logger(__name__)

FALLBACK_PLANS = {
    "full": ["financial_analysis", "forensic_investigation", "governance", "document_intelligence", "peer_analysis"],
    "financial_health": ["financial_analysis", "forensic_investigation", "peer_analysis"],
    "forensic": ["forensic_investigation", "financial_analysis", "document_intelligence"],
    "governance": ["governance", "document_intelligence"],
    "documents": ["document_intelligence"],
    "peer": ["peer_analysis", "financial_analysis"],
}
INVESTIGATION_TYPES = list(FALLBACK_PLANS)


class InvState(TypedDict, total=False):
    investigation_id: str
    company_id: int
    investigation_type: str
    question: str
    consolidation: str
    plan: dict
    queue: list[str]
    results: Annotated[dict, operator.or_]
    synthesis: dict


def _now():
    return datetime.now(UTC)


def availability(db, company_id: int, consolidation: str) -> dict:
    return {
        "financial_years": db.scalar(select(func.count(func.distinct(FinancialStatement.fiscal_year))).where(
            FinancialStatement.company_id == company_id, FinancialStatement.consolidation == consolidation)) or 0,
        "documents": db.scalar(select(func.count(Document.id)).where(Document.company_id == company_id,
                                                                     Document.status == "processed")) or 0,
        "governance_records": db.scalar(select(func.count(GovernanceRecord.id)).where(
            GovernanceRecord.company_id == company_id)) or 0,
        "peers": db.scalar(select(func.count(PeerRelationship.id)).where(
            PeerRelationship.company_id == company_id)) or 0,
    }


def _allowed_agents(av: dict) -> set[str]:
    ok = set()
    if av["financial_years"]:
        ok |= {"financial_analysis", "forensic_investigation"}
    if av["documents"]:
        ok.add("document_intelligence")
    if av["governance_records"]:
        ok.add("governance")
    if av["peers"] and av["financial_years"]:
        ok.add("peer_analysis")
    return ok


# ----------------------------------------------------------------------------------------------- nodes
def plan_node(state: InvState) -> dict:
    db = SessionLocal()
    inv_id = state["investigation_id"]
    try:
        update_agent(db, inv_id, "orchestrator", status="running", started_at=_now(), stage="Assessing available data")
        inv = db.get(Investigation, inv_id)
        inv.status, inv.started_at = "running", inv.started_at or _now()
        db.commit()
        company = db.get(Company, state["company_id"])
        av = availability(db, state["company_id"], state["consolidation"])
        allowed = _allowed_agents(av)
        llm = get_llm()
        s = get_settings()
        key = hashlib.sha256(json.dumps([state["company_id"], state["investigation_type"], state.get("question"),
                                         av, s.prompt_version, llm.model], default=str).encode()).hexdigest()
        plan = cache_get(db, key)
        llm_status = "cached" if plan else None
        if not allowed:  # nothing can run: don't spend a request planning
            plan, llm_status = {"restated_question": state.get("question") or "", "steps": [],
                                "rationale": f"No data available for any agent on the {state['consolidation']} basis."}, \
                "not_needed"
        if plan is None:
            try:
                update_agent(db, inv_id, "orchestrator", stage=f"Planning investigation with {llm.model}")
                r = llm.generate(agent="orchestrator", system=prompts.ORCHESTRATOR, schema=InvestigationPlan,
                                 investigation_id=inv_id,
                                 contents=(f"Company: {company.name} ({company.nse_symbol}); industry: "
                                           f"{company.industry_group.name if company.industry_group else 'n/a'}; "
                                           f"sample data: {company.is_sample}\nInvestigation type: "
                                           f"{state['investigation_type']}\nUser question: "
                                           f"{state.get('question') or '(none — full investigation)'}\n"
                                           f"Data available: {json.dumps(av)}\n"
                                           f"Agents that have data: {sorted(allowed)}"))
                plan = r.parsed.model_dump()
                llm_status = "ok"
                cache_put(db, state["company_id"], "orchestrator", key, key, llm.model, plan, None)
            except LLMUnavailable as e:
                llm_status = e.reason
                plan = {"restated_question": state.get("question") or "Full forensic investigation",
                        "rationale": f"Deterministic default plan for '{state['investigation_type']}' "
                                     f"(LLM unavailable: {e.reason}).",
                        "steps": [{"agent": a, "objective": SPECS[a].title, "document_queries": []}
                                  for a in FALLBACK_PLANS.get(state["investigation_type"], FALLBACK_PLANS["full"])]}
        # enforce: known agents, available data, no duplicates
        steps, seen = [], set()
        for st in plan["steps"]:
            if st["agent"] in allowed and st["agent"] not in seen:
                steps.append(st)
                seen.add(st["agent"])
        dropped = [st["agent"] for st in plan["steps"] if st["agent"] not in allowed]
        if not steps and allowed:
            steps = [{"agent": a, "objective": SPECS[a].title, "document_queries": []}
                     for a in FALLBACK_PLANS["full"] if a in allowed]
        plan = {**plan, "steps": steps, "dropped_for_missing_data": dropped, "data_availability": av}
        for i, st in enumerate(steps, start=1):
            if not db.scalar(select(InvestigationAgent).where(InvestigationAgent.investigation_id == inv_id,
                                                              InvestigationAgent.agent_name == st["agent"])):
                db.add(InvestigationAgent(investigation_id=inv_id, agent_name=st["agent"], sequence=i,
                                          status="pending", stage=st["objective"][:255]))
        inv.plan = plan
        db.commit()
        update_agent(db, inv_id, "orchestrator", status="completed", completed_at=_now(), llm_status=llm_status,
                     iterations=1 if llm_status == "ok" else 0, stage="Plan ready",
                     output={"plan": plan})
        return {"plan": plan, "queue": [st["agent"] for st in steps], "results": {}}
    finally:
        db.close()


def dispatch_node(state: InvState) -> dict:
    return {}


def route(state: InvState) -> list[str] | str:
    """Fan out: every planned specialist that has not produced a result runs in the same step (in parallel).
    Actual LLM concurrency is still capped by LLM_MAX_CONCURRENCY in the Gemini client."""
    pending = [a for a in state.get("queue", []) if a not in state.get("results", {})]
    return pending or "synthesize"


def make_specialist_node(agent: str):
    def node(state: InvState) -> dict:
        db = SessionLocal()
        try:
            step = next((s for s in state["plan"]["steps"] if s["agent"] == agent), {})
            ctx = {"investigation_id": state["investigation_id"], "company_id": state["company_id"],
                   "question": state.get("question"), "investigation_type": state["investigation_type"],
                   "consolidation": state["consolidation"], "objective": step.get("objective"),
                   "document_queries": step.get("document_queries") or []}
            res = run_specialist(db, agent, ctx)
            return {"results": {agent: {"output": res["output"], "llm_status": res["llm_status"],
                                        "evidence": res["evidence"]}}}
        except Exception as e:
            db.rollback()
            log.exception("Agent %s failed", agent)
            update_agent(db, state["investigation_id"], agent, status="failed", error=f"{type(e).__name__}: {e}",
                         completed_at=_now(), stage="Failed")
            return {"results": {agent: {"error": f"{type(e).__name__}: {e}"}}}
        finally:
            db.close()
    node.__name__ = f"{agent}_node"
    return node


def _fallback_synthesis(results: dict) -> dict:
    findings = []
    for agent, r in results.items():
        for f in (r.get("output") or {}).get("findings", []):
            findings.append({**f, "agent": agent})
    findings.sort(key=lambda f: -SEVERITY_RANK.get(f["severity"], 0))
    seen, unique = set(), []
    for f in findings:  # the same indicator can reach synthesis via two agents (e.g. peer + forensic)
        if f["title"].lower() not in seen:
            seen.add(f["title"].lower())
            unique.append(f)
    findings = unique
    counts: dict[str, int] = {}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    summary = (f"{FALLBACK_NOTE} The specialists produced {len(findings)} findings "
               f"({', '.join(f'{v} {k}' for k, v in sorted(counts.items(), key=lambda kv: -SEVERITY_RANK[kv[0]]))}). "
               "The highest-severity indicators are listed below with their evidence.")
    return {"executive_summary": summary, "key_findings": findings[:10],
            "limitations": ["Narrative synthesis was not generated because the language model was unavailable."],
            "further_investigation": [], "fallback": True}


def synthesize_node(state: InvState) -> dict:
    db = SessionLocal()
    inv_id = state["investigation_id"]
    try:
        update_agent(db, inv_id, "synthesis", status="running", started_at=_now(), stage="Consolidating findings")
        results = state.get("results", {})
        all_evidence = [e for r in results.values() for e in r.get("evidence", [])]
        compact = {a: {"summary": (r.get("output") or {}).get("summary"),
                       "findings": (r.get("output") or {}).get("findings", []),
                       "data_gaps": (r.get("output") or {}).get("data_gaps", []),
                       "llm_status": r.get("llm_status"), "error": r.get("error")} for a, r in results.items()}
        cited = {i for r in compact.values() for f in r["findings"] for i in f.get("evidence_ids", [])}
        index = "\n".join(f"{e['id']}: {e['label']}" for e in all_evidence if e["id"] in cited)
        llm = get_llm()
        # fingerprint the substance only (not llm_status, which differs between fresh and cached runs)
        substance = {a: {k: v for k, v in r.items() if k != "llm_status"} for a, r in compact.items()}
        fp = hashlib.sha256(json.dumps([substance, state.get("question")], sort_keys=True,
                                       default=str).encode()).hexdigest()
        key = hashlib.sha256(f"synth|{state['company_id']}|{fp}|{get_settings().prompt_version}|{llm.model}"
                             .encode()).hexdigest()
        synth = cache_get(db, key)
        llm_status = "cached" if synth else None
        if not any(r.get("evidence") for r in results.values()):
            synth, llm_status = {"executive_summary": "No specialist agent had data to analyse, so no synthesis was "
                                                      "generated.", "key_findings": [], "further_investigation": [],
                                 "limitations": [f"No data on the {state['consolidation']} basis."],
                                 "fallback": True}, "not_needed"
        if synth is None:
            try:
                update_agent(db, inv_id, "synthesis", stage=f"Writing synthesis with {llm.model}")
                r = llm.generate(agent="synthesis", system=prompts.SYNTHESIS, schema=SynthesisOutput,
                                 investigation_id=inv_id,
                                 contents=(f"User question: {state.get('question') or '(full investigation)'}\n"
                                           f"Plan: {state['plan'].get('restated_question')}\n\nSPECIALIST OUTPUTS:\n"
                                           f"{json.dumps(compact, default=str)}\n\nEVIDENCE INDEX:\n{index}"))
                synth = validate_output({"findings": r.parsed.model_dump()["key_findings"]}, all_evidence)
                synth = {**r.parsed.model_dump(), "key_findings": synth["findings"]}
                llm_status = "ok"
                cache_put(db, state["company_id"], "synthesis", key, fp, llm.model, synth, None)
            except LLMUnavailable as e:
                synth, llm_status = _fallback_synthesis(results), e.reason
        update_agent(db, inv_id, "synthesis", status="completed", completed_at=_now(), llm_status=llm_status,
                     stage="Synthesis complete", output=synth, iterations=1 if llm_status == "ok" else 0)
        return {"synthesis": synth}
    finally:
        db.close()


def finalize_node(state: InvState) -> dict:
    db = SessionLocal()
    inv_id = state["investigation_id"]
    try:
        inv = db.get(Investigation, inv_id)
        report = build_report(db, inv, state.get("plan", {}), state.get("results", {}), state.get("synthesis", {}))
        tot = db.execute(select(func.count(ApiUsageLog.id), func.coalesce(func.sum(ApiUsageLog.input_tokens), 0),
                                func.coalesce(func.sum(ApiUsageLog.output_tokens), 0))
                         .where(ApiUsageLog.investigation_id == inv_id, ApiUsageLog.request_kind == "generate",
                                ApiUsageLog.status == "success")).one()
        inv.llm_calls, inv.input_tokens, inv.output_tokens = int(tot[0]), int(tot[1]), int(tot[2])
        agents = db.scalars(select(InvestigationAgent).where(InvestigationAgent.investigation_id == inv_id)).all()
        degraded = any(a.status == "failed" for a in agents) or any(
            a.llm_status not in (None, "ok", "cached", "not_needed") for a in agents)
        inv.report = report
        inv.status = "partial" if degraded else "completed"
        if not any(r.get("evidence") for r in state.get("results", {}).values()):
            inv.status = "failed"
            inv.error = (f"No agent could run: no data available on the {inv.consolidation} basis "
                         f"(availability: {state.get('plan', {}).get('data_availability')}).")
        inv.completed_at = _now()
        db.commit()
        return {}
    finally:
        db.close()


def build_graph() -> StateGraph:
    g = StateGraph(InvState)
    g.add_node("plan", plan_node)
    g.add_node("dispatch", dispatch_node)
    for a in SPECS:
        g.add_node(a, make_specialist_node(a))
        g.add_edge(a, "synthesize")  # parallel specialists all finish before synthesis starts
    g.add_node("synthesize", synthesize_node)
    g.add_node("finalize", finalize_node)
    g.add_edge(START, "plan")
    g.add_edge("plan", "dispatch")
    g.add_conditional_edges("dispatch", route, {**{a: a for a in SPECS}, "synthesize": "synthesize"})
    g.add_edge("synthesize", "finalize")
    g.add_edge("finalize", END)
    return g


__all__ = ["DISCLAIMER", "INVESTIGATION_TYPES", "build_graph"]
