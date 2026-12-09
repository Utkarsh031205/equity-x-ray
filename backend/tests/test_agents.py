import re

import pytest
from sqlalchemy import func, select

from app.agents import prompts, specialists
from app.agents.graph import build_graph
from app.agents.runner import checkpointer, create_investigation, run_investigation
from app.agents.tools import run_tool
from app.database.models import ApiUsageLog, Company, Investigation, InvestigationAgent, InvestigationFinding
from app.database.session import SessionLocal
from app.llm.gemini_client import set_llm
from app.services.report_service import render_pdf
from tests.fakes import FakeResp, json_resp, make_client


def company_id(symbol):
    db = SessionLocal()
    try:
        return db.scalar(select(Company.id).where(Company.nse_symbol == symbol))
    finally:
        db.close()


def fake_handler(model, contents, config):
    system = config.system_instruction
    text = contents if isinstance(contents, str) else str(contents)
    if system == prompts.ORCHESTRATOR:
        return json_resp({"restated_question": "Assess cash quality", "rationale": "r", "steps": [
            {"agent": a, "objective": f"objective for {a}",
             "document_queries": ["auditor emphasis of matter"] if a == "document_intelligence" else []}
            for a in ("financial_analysis", "forensic_investigation", "governance", "document_intelligence",
                      "peer_analysis")]})
    if system == prompts.DOCUMENT_TOOLS:
        return FakeResp(function_calls=[{"name": "search_documents", "args": {"query": "trade receivables overdue"}}])
    if system == prompts.SYNTHESIS:
        ids = re.findall(r"\b([A-Z]{2}-\d+):", text)[:2]
        return json_resp({"executive_summary": "Summary.", "limitations": ["l"], "further_investigation": ["f"],
                          "key_findings": [{"title": "k", "severity": "high", "statement": "s",
                                            "evidence_ids": ids + ["XX-99"], "basis": "data"}]})
    ids = re.findall(r"^([A-Z]{2}-\d+) \[", text, re.M)
    return json_resp({"summary": "agent summary", "data_gaps": [],
                      "findings": [{"title": "t", "severity": "moderate", "statement": "s",
                                    "evidence_ids": ids[:1] + ["ZZ-9"], "basis": "data"},
                                   {"title": "u", "severity": "low", "statement": "s2", "evidence_ids": ["NOPE-1"],
                                    "basis": "data"}]})


@pytest.fixture()
def fake_llm(seeded_db):
    client, sdk = make_client(handler=fake_handler)
    set_llm(client)
    yield sdk
    set_llm(None)


def _inv(inv_id):
    db = SessionLocal()
    inv = db.get(Investigation, inv_id)
    agents = {a.agent_name: a for a in db.scalars(select(InvestigationAgent).where(
        InvestigationAgent.investigation_id == inv_id))}
    db.close()
    return inv, agents


def test_investigation_without_llm_degrades_gracefully(seeded_db):
    set_llm(None)
    inv_id = create_investigation(company_id("DEMO-SHIL"), "full", "Is there anything concerning?")
    run_investigation(inv_id)
    inv, agents = _inv(inv_id)
    assert inv.status == "partial" and inv.llm_calls == 0
    assert set(agents) >= {"orchestrator", "financial_analysis", "forensic_investigation", "governance",
                           "document_intelligence", "peer_analysis", "synthesis"}
    assert all(a.status in ("completed", "skipped") for a in agents.values())
    assert agents["synthesis"].llm_status == "not_configured"
    rep = inv.report
    assert rep["synthesis_fallback"] and rep["key_findings"]
    assert any("SAMPLE DATA" in x for x in rep["limitations"])
    assert any(o["opinion"] == "qualified" for o in rep["auditor_observations"])
    assert render_pdf(rep)[:5] == b"%PDF-"


def test_full_investigation_with_llm_budget_and_validation(fake_llm):
    inv_id = create_investigation(company_id("DEMO-KODA"), "full", "Why did operating cash flow decline?")
    run_investigation(inv_id)
    inv, agents = _inv(inv_id)
    assert inv.status == "completed", inv.error
    # plan 1 + 4 specialists + document (function-calling round + interpretation) 2 + synthesis 1 = 8
    assert 6 <= inv.llm_calls <= 9 and inv.input_tokens > 0
    db = SessionLocal()
    findings = db.scalars(select(InvestigationFinding).where(InvestigationFinding.investigation_id == inv_id)).all()
    db.close()
    for f in findings:
        assert all(not r["id"].startswith(("ZZ", "NOPE", "XX")) for r in f.evidence_refs)
    unsupported = [f for f in agents["financial_analysis"].output["findings"] if f.get("unsupported")]
    assert unsupported and unsupported[0]["basis"] == "interpretation"
    doc_ev = agents["document_intelligence"].output["evidence"]
    assert any(e["kind"] == "passage" and e["source"]["page"] for e in doc_ev)
    assert any(t["tool"] == "search_documents" for t in agents["document_intelligence"].tools_called)
    assert all(e["id"] != "XX-99" for f in inv.report["key_findings"] for e in f["evidence"])


def test_rerun_uses_agent_cache(fake_llm):
    cid = company_id("DEMO-VELO")
    first = create_investigation(cid, "financial_health", "Is debt a concern?")
    run_investigation(first)
    second = create_investigation(cid, "financial_health", "Is debt a concern?")
    run_investigation(second)
    inv, agents = _inv(second)
    assert inv.llm_calls == 0
    assert all(a.llm_status in ("cached", "not_needed") for a in agents.values())


def test_interrupted_investigation_resumes_from_checkpoint(fake_llm):
    inv_id = create_investigation(company_id("DEMO-AROG"), "governance", "Governance concerns?")
    db = SessionLocal()
    inv = db.get(Investigation, inv_id)
    initial = {"investigation_id": inv_id, "company_id": inv.company_id, "investigation_type": "governance",
               "question": inv.question, "consolidation": "consolidated"}
    db.close()
    config = {"configurable": {"thread_id": inv_id}, "recursion_limit": 40}
    with checkpointer() as saver:  # simulate a crash right after planning
        build_graph().compile(checkpointer=saver, interrupt_after=["plan"]).invoke(initial, config)
    db = SessionLocal()
    db.get(Investigation, inv_id).status = "interrupted"
    db.commit()
    db.close()
    run_investigation(inv_id, resume=True)
    inv, agents = _inv(inv_id)
    assert inv.status == "completed"
    db = SessionLocal()
    plans = db.scalar(select(func.count(ApiUsageLog.id)).where(ApiUsageLog.investigation_id == inv_id,
                                                               ApiUsageLog.agent_name == "orchestrator"))
    db.close()
    assert plans <= 1  # plan was not redone on resume (0 if the plan came from cache)


def test_failing_agent_is_isolated(fake_llm, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("simulated tool outage")
    monkeypatch.setattr(specialists.SPECS["peer_analysis"], "gather", boom)
    inv_id = create_investigation(company_id("DEMO-TRIK"), "financial_health", None)
    run_investigation(inv_id)
    inv, agents = _inv(inv_id)
    assert agents["peer_analysis"].status == "failed" and "simulated" in agents["peer_analysis"].error
    assert agents["financial_analysis"].status == "completed"
    assert inv.status == "partial"


def test_tool_permissions_enforced(db):
    res = run_tool(db, "get_governance", {"company_id": 1}, allowed={"get_ratios"})
    assert "not permitted" in res["error"]
    assert "error" in run_tool(db, "no_such_tool", {})


def test_specialists_run_in_parallel_within_concurrency_cap(seeded_db):
    import threading
    import time as _t
    state = {"now": 0, "peak": 0}
    lock = threading.Lock()

    def slow_handler(model, contents, config):
        with lock:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
        _t.sleep(0.25)
        with lock:
            state["now"] -= 1
        return fake_handler(model, contents, config)

    client, _ = make_client(handler=slow_handler, llm_max_concurrency=3)
    set_llm(client)
    try:
        inv_id = create_investigation(company_id("DEMO-SHIL"), "full", "parallel?")
        run_investigation(inv_id)
    finally:
        set_llm(None)
    inv, agents = _inv(inv_id)
    assert inv.status == "completed"
    assert all(agents[a].status == "completed" for a in ("financial_analysis", "forensic_investigation", "governance",
                                                         "document_intelligence", "peer_analysis"))
    assert 2 <= state["peak"] <= 3  # specialists overlapped, never beyond LLM_MAX_CONCURRENCY
