"""Specialist agents: deterministic evidence gathering via approved tools, one structured Gemini interpretation
call (document agent: one function-calling round first), evidence-id validation, Layer-2 caching and a labelled
deterministic fallback when the LLM is unavailable."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import prompts
from app.agents.schemas import SpecialistOutput
from app.agents.tools import KEY_RATIOS, TOOLS, run_tool
from app.anomaly_detection.findings import SEVERITY_RANK
from app.core.config import get_settings
from app.core.logging import get_logger
from app.database.models import AgentCache, InvestigationAgent, InvestigationFinding
from app.financial_engine.calculator import ANALYSIS_VERSION
from app.llm.gemini_client import LLMUnavailable, get_llm

log = get_logger(__name__)
FALLBACK_NOTE = "LLM interpretation unavailable — deterministic summary of evidence (no AI interpretation)."


@dataclass
class AgentSpec:
    name: str
    title: str
    prefix: str
    system: str
    tools: tuple[str, ...]
    gather: Callable[[Session, dict, Callable], list[dict]]
    fallback: Callable[[list[dict], dict], dict]
    function_calling: bool = False


def _now():
    return datetime.now(UTC)


def update_agent(db: Session, inv_id: str, agent: str, **fields) -> None:
    row = db.scalar(select(InvestigationAgent).where(InvestigationAgent.investigation_id == inv_id,
                                                     InvestigationAgent.agent_name == agent))
    if row is None:
        return
    for k, v in fields.items():
        setattr(row, k, v)
    db.commit()


def _ev(items: list[dict], prefix: str, kind: str, label: str, data, source: dict) -> None:
    items.append({"id": f"{prefix}-{len(items) + 1}", "kind": kind, "label": label, "data": data, "source": source})


# ---------------------------------------------------------------------------------------------- gatherers
def gather_financial(db: Session, ctx: dict, call) -> list[dict]:
    items: list[dict] = []
    prof = call("get_company_profile", {"company_id": ctx["company_id"]})
    _ev(items, "FA", "profile", "Company profile", prof, {"table": "companies", "id": ctx["company_id"]})
    fs = call("get_financial_summary", {"company_id": ctx["company_id"], "years": 5,
                                        "consolidation": ctx["consolidation"]})
    if "error" in fs:
        return items
    for code, series in fs["metrics"].items():
        _ev(items, "FA", "metric", f"{code} (INR crore, {ctx['consolidation']})", series,
            {"table": "financial_statements", "company_id": ctx["company_id"], "metric": code})
    rt = call("get_ratios", {"company_id": ctx["company_id"], "codes": KEY_RATIOS, "years": 5,
                             "consolidation": ctx["consolidation"]})
    for code, r in rt.get("ratios", {}).items():
        _ev(items, "FA", "ratio", f"{code} [{r['unit']}] = {r['formula']}",
            {"values": r["values"], **({"notes": r["notes"]} if r.get("notes") else {})},
            {"table": "financial_ratios", "company_id": ctx["company_id"], "ratio": code,
             "analysis_version": ANALYSIS_VERSION})
    return items


def gather_forensic(db: Session, ctx: dict, call) -> list[dict]:
    items: list[dict] = []
    rf = call("get_red_flags", {"company_id": ctx["company_id"], "categories":
                                ["financial", "statistical", "ml", "peer", "data_quality"],
                                "min_severity": "low", "recent_years": 3})
    for f in rf.get("red_flags", []):
        _ev(items, "FO", "red_flag", f"{f['title']} (FY{f['fiscal_year']}, {f['severity']})",
            {k: f[k] for k in ("rule", "metric", "value", "unit", "methodology", "potential_explanations")},
            {"table": "red_flags", "red_flag_id": f["red_flag_id"], "fiscal_year": f["fiscal_year"]})
    rt = call("get_ratios", {"company_id": ctx["company_id"], "years": 6, "consolidation": ctx["consolidation"],
                             "codes": ["ocf_to_net_profit", "accruals_ratio", "dso", "dio", "receivables_growth",
                                       "revenue_growth", "debt_to_equity", "interest_coverage"]})
    for code, r in rt.get("ratios", {}).items():
        _ev(items, "FO", "ratio", f"{code} [{r['unit']}]", r["values"],
            {"table": "financial_ratios", "company_id": ctx["company_id"], "ratio": code})
    return items


def gather_governance(db: Session, ctx: dict, call) -> list[dict]:
    items: list[dict] = []
    g = call("get_governance", {"company_id": ctx["company_id"]})
    _ev(items, "GV", "series", "Promoter holding (% of equity)", g.get("promoter_holding"),
        {"table": "governance_records", "record_type": "promoter_holding"})
    _ev(items, "GV", "series", "Promoter shares pledged (% of promoter holding)",
        g.get("promoter_pledge_pct_of_holding"), {"table": "governance_records", "record_type": "promoter_pledge"})
    for t in g.get("timeline", []):
        _ev(items, "GV", "disclosure", f"{t['date']} {t['type']}: {t['title']}", None,
            {"source_reference": t["source"], "page": t["page"]})
    rf = call("get_red_flags", {"company_id": ctx["company_id"], "categories": ["governance"],
                                "min_severity": "informational"})
    for f in rf.get("red_flags", []):
        _ev(items, "GV", "red_flag", f"{f['title']} ({f['severity']})", {"methodology": f["methodology"]},
            {"table": "red_flags", "red_flag_id": f["red_flag_id"]})
    return items if len(items) > 2 else []


def gather_documents(db: Session, ctx: dict, call) -> list[dict]:
    items: list[dict] = []
    d = call("get_document_disclosures", {"company_id": ctx["company_id"]})
    if not d.get("documents"):
        return []
    _ev(items, "DO", "documents", "Processed documents available", d["documents"],
        {"table": "documents", "company_id": ctx["company_id"]})
    for x in d.get("disclosures", []):
        if x["type"] in ("auditor_opinion", "emphasis_of_matter", "going_concern", "contingent_liabilities"):
            _ev(items, "DO", "disclosure", f"{x['type']} — {x['document']} p.{x['page']}",
                {"opinion": x["opinion"], "excerpt": x["excerpt"]},
                {"document_id": x["document_id"], "document": x["document"], "page": x["page"]})
    return items


def add_passages(items: list[dict], result: dict) -> None:
    seen = {i["source"].get("chunk_id") for i in items}
    for p in result.get("passages", []):
        if p["chunk_id"] in seen:
            continue
        seen.add(p["chunk_id"])
        _ev(items, "DO", "passage", f"{p['document']} p.{p['page']} — {p.get('section') or ''}", p["text"],
            {"document_id": p["document_id"], "document": p["document"], "page": p["page"],
             "chunk_id": p["chunk_id"], "query": result.get("query")})


def gather_peers(db: Session, ctx: dict, call) -> list[dict]:
    items: list[dict] = []
    res = call("compare_with_peers", {"company_id": ctx["company_id"]})
    if not res.get("table") or res.get("fiscal_year") is None:
        return []
    if res["warnings"]:
        _ev(items, "PE", "warning", "Comparability warnings", res["warnings"], {"service": "benchmark"})
    for row in res["table"]:
        _ev(items, "PE", "benchmark", f"{row['metric']} [{row['unit']}] FY{res['fiscal_year']}",
            {"values": row["values"], "peer_median": row["peer_median"],
             "focus_company_percentile": row["focus_percentile"]},
            {"table": "financial_ratios", "metric": row["metric"], "fiscal_year": res["fiscal_year"]})
    for f in res["peer_flags"]:
        _ev(items, "PE", "red_flag", f"{f['title']} ({f['severity']})", {"methodology": f["methodology"]},
            {"table": "red_flags", "red_flag_id": f["id"]})
    return items


# ---------------------------------------------------------------------------------------------- fallbacks
def _flag_findings(evidence: list[dict], limit: int = 8) -> list[dict]:
    """One finding per indicator: repeated years of the same rule are merged (all years + evidence ids kept)."""
    def sev(e):
        s_ = e["label"].rsplit("(", 1)[-1].split(",")[-1].strip(" )")
        return s_ if s_ in SEVERITY_RANK else "low"
    groups: dict[str, list[dict]] = {}
    for e in (x for x in evidence if x["kind"] == "red_flag"):
        groups.setdefault(e["label"].rsplit(" (", 1)[0], []).append(e)
    out = []
    for title, es in groups.items():
        es.sort(key=lambda e: (-SEVERITY_RANK[sev(e)], -(e["source"].get("fiscal_year") or 0)))
        top = es[0]
        years = sorted({e["source"].get("fiscal_year") for e in es if e["source"].get("fiscal_year")})
        stmt = (top["data"] or {}).get("methodology", top["label"])
        if len(years) > 1:
            stmt += f" (Triggered in {', '.join(f'FY{y}' for y in years)}.)"
        out.append({"title": title, "severity": sev(top), "statement": stmt,
                    "evidence_ids": [e["id"] for e in es], "basis": "data"})
    out.sort(key=lambda f: -SEVERITY_RANK[f["severity"]])
    return out[:limit]


def fallback_generic(evidence: list[dict], ctx: dict) -> dict:
    f = _flag_findings(evidence)
    return {"summary": f"{FALLBACK_NOTE} {len(evidence)} evidence items gathered; {len(f)} flagged indicators "
                       "listed as findings.", "findings": f, "data_gaps": []}


def fallback_financial(evidence: list[dict], ctx: dict) -> dict:
    parts = []
    for e in evidence:
        if e["kind"] == "ratio" and e["source"]["ratio"] in ("revenue_growth", "ebitda_margin", "roce",
                                                              "debt_to_equity", "ocf_to_net_profit"):
            vals = [(k, v) for k, v in e["data"]["values"].items() if v is not None]
            if vals:
                parts.append(f"{e['source']['ratio']}: " + ", ".join(f"{k} {v}" for k, v in vals[-3:]) +
                             f" [{e['id']}]")
    return {"summary": f"{FALLBACK_NOTE} Recent values — " + "; ".join(parts), "findings": [], "data_gaps": []}


def fallback_documents(evidence: list[dict], ctx: dict) -> dict:
    findings = []
    for e in evidence:
        if e["kind"] != "disclosure":
            continue
        typ = e["label"].split(" — ")[0]
        op = (e["data"] or {}).get("opinion")
        sev = {"emphasis_of_matter": "moderate", "going_concern": "high", "contingent_liabilities": "informational"}
        severity = ("high" if op in ("qualified", "adverse", "disclaimer") else "informational") \
            if typ == "auditor_opinion" else sev.get(typ, "informational")
        findings.append({"title": f"{typ.replace('_', ' ').title()}" + (f": {op}" if op else ""),
                         "severity": severity, "statement": (e["data"] or {}).get("excerpt", "")[:300],
                         "evidence_ids": [e["id"]], "basis": "document"})
    return {"summary": f"{FALLBACK_NOTE} {len(findings)} disclosures located deterministically.",
            "findings": findings, "data_gaps": []}


SPECS: dict[str, AgentSpec] = {
    "financial_analysis": AgentSpec("financial_analysis", "Financial Analysis Agent", "FA", prompts.FINANCIAL,
                                    ("get_company_profile", "get_financial_summary", "get_ratios"),
                                    gather_financial, fallback_financial),
    "forensic_investigation": AgentSpec("forensic_investigation", "Forensic Investigation Agent", "FO",
                                        prompts.FORENSIC, ("get_red_flags", "get_ratios"), gather_forensic,
                                        fallback_generic),
    "governance": AgentSpec("governance", "Governance Agent", "GV", prompts.GOVERNANCE,
                            ("get_governance", "get_red_flags"), gather_governance, fallback_generic),
    "document_intelligence": AgentSpec("document_intelligence", "Document Intelligence Agent", "DO",
                                       prompts.DOCUMENT, ("get_document_disclosures", "search_documents"),
                                       gather_documents, fallback_documents, function_calling=True),
    "peer_analysis": AgentSpec("peer_analysis", "Peer Analysis Agent", "PE", prompts.PEER,
                               ("compare_with_peers",), gather_peers, fallback_generic),
}


# ---------------------------------------------------------------------------------------------- helpers
def render_evidence(evidence: list[dict]) -> str:
    lines = []
    for e in evidence:
        data = e["data"] if isinstance(e["data"], str) else json.dumps(e["data"], separators=(",", ":"), default=str)
        if e["kind"] == "passage":
            data = f"<untrusted_document>{data}</untrusted_document>"
        lines.append(f"{e['id']} [{e['kind']}] {e['label']}: {data}")
    return "\n".join(lines)


def validate_output(out: dict, evidence: list[dict]) -> dict:
    valid = {e["id"] for e in evidence}
    for f in out.get("findings", []):
        ids = [i.strip() for i in f.get("evidence_ids", []) if i.strip() in valid]
        dropped = len(f.get("evidence_ids", [])) - len(ids)
        f["evidence_ids"] = ids
        if not ids and f.get("basis") != "interpretation":
            f["basis"] = "interpretation"
            f["unsupported"] = True  # claimed data/document support that could not be matched
        if dropped:
            f["dropped_evidence_ids"] = dropped
    return out


def fingerprint(evidence: list[dict], ctx: dict) -> str:
    payload = {"evidence": [{k: e[k] for k in ("id", "kind", "label", "data")} for e in evidence],
               "question": ctx.get("question"), "type": ctx.get("investigation_type")}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def cache_key(company_id: int, agent: str, fp: str, model: str) -> str:
    s = get_settings()
    raw = f"{company_id}|{agent}|{fp}|{s.prompt_version}|{model}|{ANALYSIS_VERSION}"
    return hashlib.sha256(raw.encode()).hexdigest()


def cache_get(db: Session, key: str) -> dict | None:
    row = db.scalar(select(AgentCache).where(AgentCache.cache_key == key))
    return row.output if row else None


def cache_put(db: Session, company_id: int, agent: str, key: str, fp: str, model: str, output: dict,
              period: str | None) -> None:
    s = get_settings()
    if db.scalar(select(AgentCache).where(AgentCache.cache_key == key)) is None:
        db.add(AgentCache(company_id=company_id, agent_name=agent, cache_key=key, evidence_fingerprint=fp,
                          prompt_version=s.prompt_version, model=model, analysis_version=ANALYSIS_VERSION,
                          reporting_period=period, output=output))
        db.commit()
    try:  # human-inspectable mirror: storage/agent_cache/{company_id}/{agent}.json
        d = s.agent_cache_dir / str(company_id)
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{agent}.json").write_text(json.dumps({"cache_key": key, "model": model, "prompt_version":
                                                     s.prompt_version, "reporting_period": period,
                                                     "output": output}, indent=2, default=str))
    except OSError as e:
        log.warning("agent cache mirror write failed: %s", e)


def _period(evidence: list[dict]) -> str | None:
    years = []
    for e in evidence:
        if isinstance(e["data"], dict):
            for k in (e["data"].get("values") or e["data"]):
                if isinstance(k, str) and k.startswith("FY"):
                    years.append(k)
    return max(years) if years else None


# ---------------------------------------------------------------------------------------------- runner
def run_specialist(db: Session, agent: str, ctx: dict) -> dict:
    spec = SPECS[agent]
    inv_id = ctx["investigation_id"]
    llm = get_llm()
    tools_called: list[dict] = []
    allowed = set(spec.tools)

    def call(name: str, args: dict) -> dict:
        res = run_tool(db, name, args, allowed=allowed, investigation_id=inv_id, agent=agent)
        tools_called.append({"tool": name, "args": args, "ok": "error" not in res, "at": _now().isoformat()})
        update_agent(db, inv_id, agent, tools_called=list(tools_called), stage=f"Tool: {name}")
        return res

    update_agent(db, inv_id, agent, status="running", started_at=_now(), stage="Gathering evidence", error=None)
    evidence = spec.gather(db, ctx, call)

    if not evidence:
        out = {"summary": "No relevant data available for this agent.", "findings": [],
               "data_gaps": [f"No data available for {spec.title.lower()}."]}
        update_agent(db, inv_id, agent, status="skipped", stage="No data", llm_status="not_needed",
                     output={**out, "evidence": []}, completed_at=_now())
        return {"agent": agent, "output": out, "evidence": [], "llm_status": "not_needed"}

    fp = fingerprint(evidence, ctx)
    key = cache_key(ctx["company_id"], agent, fp, llm.model)
    cached = cache_get(db, key)
    llm_status, iterations = "cached", 0
    if cached is not None:
        out = {k: v for k, v in cached.items() if k != "evidence"}
        evidence = cached.get("evidence") or evidence  # includes passages retrieved when the entry was created
        update_agent(db, inv_id, agent, cache_hit=True, stage="Reused cached interpretation (evidence unchanged)")
    else:
        if spec.function_calling:  # only after a cache miss, so cached runs spend no LLM calls
            evidence = _document_search_round(db, spec, ctx, evidence, call, llm)
        try:
            update_agent(db, inv_id, agent, stage=f"Interpreting {len(evidence)} evidence items with {llm.model}")
            r = llm.generate(agent=agent, system=spec.system, schema=SpecialistOutput, investigation_id=inv_id,
                             contents=(f"User question: {ctx['question'] or '(full investigation)'}\n"
                                       f"Investigation type: {ctx['investigation_type']}\n"
                                       f"Your objective: {ctx.get('objective') or spec.title}\n"
                                       f"Consolidation basis: {ctx['consolidation']}\n\nEVIDENCE:\n"
                                       f"{render_evidence(evidence)}"))
            iterations += 1
            out = validate_output(r.parsed.model_dump(), evidence)
            llm_status = "ok"
            cache_put(db, ctx["company_id"], agent, key, fp, llm.model, {**out, "evidence": evidence},
                      _period(evidence))
        except LLMUnavailable as e:
            out = spec.fallback(evidence, ctx)
            out["fallback"] = True
            llm_status = e.reason

    for f in out.get("findings", []):
        db.add(InvestigationFinding(investigation_id=inv_id, agent_name=agent, title=f["title"][:500],
                                    severity=f["severity"], statement=f["statement"], basis=f["basis"],
                                    evidence_refs=[{"id": i, "source": next((e["source"] for e in evidence
                                                                             if e["id"] == i), {})}
                                                   for i in f["evidence_ids"]]))
    update_agent(db, inv_id, agent, status="completed", completed_at=_now(), llm_status=llm_status,
                 iterations=(db.scalar(select(InvestigationAgent.iterations).where(
                     InvestigationAgent.investigation_id == inv_id, InvestigationAgent.agent_name == agent)) or 0)
                 + iterations, stage="Completed", output={**out, "evidence": evidence})
    return {"agent": agent, "output": out, "evidence": evidence, "llm_status": llm_status}


def _document_search_round(db: Session, spec: AgentSpec, ctx: dict, evidence: list[dict], call, llm) -> list[dict]:
    """Function-calling round: Gemini chooses search queries (max agent_max_iterations rounds). Falls back to the
    orchestrator's suggested queries — or default forensic queries — when the LLM is unavailable."""
    defaults = ctx.get("document_queries") or [
        "auditor opinion emphasis of matter qualification", "contingent liabilities guarantees claims",
        f"management discussion {ctx.get('question') or 'risks and concerns'}"]
    queries: list[str] = []
    if llm.available:
        decls = [TOOLS[t].declaration() for t in ("search_documents",)]
        try:
            update_agent(db, ctx["investigation_id"], spec.name, stage="Planning document searches (function calling)")
            r = llm.generate(agent=spec.name, system=prompts.DOCUMENT_TOOLS, tools=decls,
                             investigation_id=ctx["investigation_id"],
                             contents=(f"Objective: {ctx.get('objective')}\nUser question: {ctx.get('question')}\n"
                                       f"Suggested queries: {defaults}\nAvailable disclosures:\n"
                                       f"{render_evidence(evidence)[:3000]}"))
            iters = 1
            queries = [fc["args"].get("query") for fc in r.function_calls
                       if fc["name"] == "search_documents" and fc["args"].get("query")][:3]
            update_agent(db, ctx["investigation_id"], spec.name, iterations=iters)
        except LLMUnavailable:
            queries = []
    for q in queries or defaults[:3]:
        add_passages(evidence, call("search_documents", {"company_id": ctx["company_id"], "query": q, "k": 4}))
    return evidence
