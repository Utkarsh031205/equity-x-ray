"""AI Financial Research Assistant: Gemini native function calling over EquityX-Ray's deterministic tools.

The assistant may only state company-specific facts that came back from a tool call in this conversation turn;
answers cite tool results as [T1], [T2]… which the API resolves to the tool name, arguments and (for documents)
document name and page. Answers given without any tool call are flagged as ungrounded in the response."""
from __future__ import annotations

import json
import uuid

from google.genai import types
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.prompts import COMMON_RULES
from app.agents.tools import TOOLS, run_tool
from app.core.config import get_settings
from app.database.models import ChatMessage
from app.llm.gemini_client import LLMUnavailable, get_llm

ASSISTANT_TOOLS = ("search_companies", "get_company_profile", "get_financial_summary", "get_ratios", "get_red_flags",
                   "get_governance", "search_documents", "get_document_disclosures", "compare_with_peers",
                   "screen_companies")
MAX_CALLS_PER_ROUND = 4

SYSTEM = """You are the EquityX-Ray Research Assistant for forensic analysis of Indian listed companies.
You MUST obtain every company-specific fact by calling the provided tools; never answer financial questions from
prior knowledge. Typical flow: search_companies to resolve a name to a company_id, then the relevant data tools.
Each tool result you receive is labelled [T#]. Cite those labels after every factual sentence, e.g.
"Receivables rose 47% in FY2025 [T3]." If tools return no data, say the data is not available in EquityX-Ray.
Companies flagged is_sample=true are FICTIONAL demo companies — say so when discussing them.
Keep answers structured and concise (short paragraphs or bullets).""" + COMMON_RULES.replace(
    "Use ONLY the evidence items provided in this request.", "Use ONLY tool results from this conversation.")


def _history(db: Session, session_id: str, limit: int = 6) -> list:
    rows = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id)
                      .order_by(ChatMessage.id.desc()).limit(limit)).all()[::-1]
    return [types.Content(role="user" if r.role == "user" else "model", parts=[types.Part.from_text(text=r.content)])
            for r in rows]


def _compact(result: dict, limit: int = 6000) -> dict:
    s = json.dumps(result, default=str)
    return result if len(s) <= limit else {"truncated": True, "data": s[:limit]}


def chat(db: Session, message: str, session_id: str | None = None, company_id: int | None = None,
         investigation_id: str | None = None) -> dict:
    session_id = session_id or str(uuid.uuid4())
    message = message.strip()[:4000]
    llm = get_llm()
    s = get_settings()
    hint = f"\n(Context: the user is viewing company_id={company_id}.)" if company_id else ""
    if investigation_id:
        from app.database.models import Investigation
        inv = db.get(Investigation, investigation_id)
        if inv is not None:
            titles = [f["title"] for f in ((inv.report or {}).get("key_findings") or [])][:8]
            hint = (f"\n(Context: the user is reviewing investigation {inv.id} on company_id={inv.company_id}, "
                    f"question: {inv.question or 'full investigation'}. Its key findings (AI-generated, verify with "
                    f"tools before relying on them): {titles})")
    contents = _history(db, session_id) + [types.Content(role="user", parts=[types.Part.from_text(text=message + hint)])]
    decls = [TOOLS[t].declaration() for t in ASSISTANT_TOOLS]
    tool_log: list[dict] = []
    answer, status = None, "ok"
    try:
        for i in range(s.assistant_max_iterations + 1):
            final = i == s.assistant_max_iterations
            r = llm.generate(agent="assistant", system=SYSTEM, contents=contents, tools=decls,
                             tool_mode="NONE" if final else None)
            if not r.function_calls or final:
                answer = r.text or "I could not produce an answer from the available tool results."
                break
            contents.append(r.content)
            parts = []
            for fc in r.function_calls[:MAX_CALLS_PER_ROUND]:
                result = run_tool(db, fc["name"], fc["args"], allowed=set(ASSISTANT_TOOLS), agent="assistant")
                label = f"T{len(tool_log) + 1}"
                tool_log.append({"label": label, "tool": fc["name"], "args": fc["args"], "result": _compact(result)})
                parts.append(types.Part.from_function_response(name=fc["name"],
                                                                response={"label": label, "result": _compact(result)}))
            contents.append(types.Content(role="user", parts=parts))
    except LLMUnavailable as e:
        status = e.reason
        why = {"budget_exceeded": "today's Gemini request budget is used up",
               "quota_exhausted": "the Gemini API key has hit its daily quota",
               "not_configured": "no Gemini API key is configured",
               "rate_limited": "Gemini is rate-limiting requests right now",
               "timeout": "Gemini did not respond in time",
               "model_unavailable": "the configured Gemini model is not available to this key"}.get(e.reason, "Gemini returned an error")
        answer = (f"I can't answer right now because {why}. "
                  "Companies, ratios, red flags, documents and benchmarks in the dashboards still work — they are "
                  "computed without the language model.")
    citations = []
    for t in tool_log:
        c = {"label": t["label"], "tool": t["tool"], "args": t["args"]}
        if t["tool"] == "search_documents":
            c["passages"] = [{"document": p["document"], "document_id": p["document_id"], "page": p["page"],
                              "section": p.get("section")} for p in t["result"].get("passages", [])]
        citations.append(c)
    grounded = bool(tool_log)
    db.add(ChatMessage(session_id=session_id, role="user", content=message))
    db.add(ChatMessage(session_id=session_id, role="assistant", content=answer, tool_calls=tool_log,
                       citations=citations))
    db.commit()
    return {"session_id": session_id, "answer": answer, "citations": citations, "tool_calls": tool_log,
            "grounded": grounded, "llm_status": status,
            "warning": None if grounded or status != "ok" else
            "No platform data was retrieved for this answer; treat it as unverified."}


def session_messages(db: Session, session_id: str) -> list[dict]:
    rows = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id)).all()
    return [{"role": r.role, "content": r.content, "citations": r.citations, "tool_calls": r.tool_calls,
             "created_at": r.created_at.isoformat()} for r in rows]
