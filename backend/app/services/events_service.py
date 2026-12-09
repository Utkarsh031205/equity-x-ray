"""Corporate event intelligence: listing, manual entry and extraction from uploaded announcements."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Company, CorporateEvent, Document, DocumentPage
from app.document_intelligence.qa import UNTRUSTED_NOTICE
from app.llm.gemini_client import LLMUnavailable, get_llm

EVENT_TYPES = ["quarterly_results", "major_contract", "merger_acquisition", "fundraising", "credit_rating_change",
               "regulatory_investigation", "auditor_resignation", "management_change", "restructuring", "other"]

_RULES = {
    "quarterly_results": r"financial results|quarter ended|outcome of (the )?board meeting",
    "major_contract": r"(order|contract) (win|worth|received|awarded)|letter of award",
    "merger_acquisition": r"acquisition|amalgamation|merger|scheme of arrangement|divest",
    "fundraising": r"qualified institutions placement|\bqip\b|rights issue|preferential (issue|allotment)|ncds?\b|"
                   r"fund rais",
    "credit_rating_change": r"credit rating|rating (upgrade|downgrade|reaffirm)|outlook (revised|negative|positive)",
    "regulatory_investigation": r"warning letter|show cause|investigation|sebi order|inspection|regulator",
    "auditor_resignation": r"resignation of (the )?(statutory )?auditor|auditor(s)? (has|have) resigned",
    "management_change": r"resignation of|appointment of|chief (executive|financial) officer|\bcfo\b|\bceo\b|"
                         r"managing director",
    "restructuring": r"restructuring|demerger|hive[- ]off|slump sale",
}
_DATE = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+(January|February|March|April|May|June|July|August|September|"
                   r"October|November|December),?\s+(20\d{2})", re.I)


def event_to_dict(e: CorporateEvent, company: Company | None = None) -> dict:
    return {"id": e.id, "company_id": e.company_id, "company_name": company.name if company else None,
            "event_type": e.event_type, "event_date": e.event_date.isoformat(), "title": e.title,
            "summary": e.summary, "source_document_id": e.source_document_id, "source_url": e.source_url,
            "source_reference": e.source_reference, "page": e.page, "extraction_method": e.extraction_method,
            "confidence": e.confidence, "is_sample": e.is_sample}


def list_events(db: Session, company_id: int | None = None, event_type: str | None = None,
                limit: int = 300) -> list[dict]:
    q = select(CorporateEvent, Company).join(Company)
    if company_id:
        q = q.where(CorporateEvent.company_id == company_id)
    if event_type:
        q = q.where(CorporateEvent.event_type == event_type)
    rows = db.execute(q.order_by(CorporateEvent.event_date.desc()).limit(limit)).all()
    return [event_to_dict(e, c) for e, c in rows]


def add_event(db: Session, *, company_id: int, event_type: str, event_date: date, title: str,
              summary: str | None = None, source_url: str | None = None, source_reference: str | None = None,
              source_document_id: int | None = None, page: int | None = None) -> CorporateEvent:
    if event_type not in EVENT_TYPES:
        raise ValueError(f"event_type must be one of {EVENT_TYPES}")
    if not (source_url or source_reference or source_document_id):
        raise ValueError("Every event needs a source (URL, reference or document).")
    e = CorporateEvent(company_id=company_id, event_type=event_type, event_date=event_date, title=title[:500],
                       summary=summary, source_url=source_url, source_reference=source_reference,
                       source_document_id=source_document_id, page=page, extraction_method="manual", confidence=1.0)
    db.add(e)
    db.flush()
    return e


class ExtractedEvent(BaseModel):
    event_type: Literal["quarterly_results", "major_contract", "merger_acquisition", "fundraising",
                        "credit_rating_change", "regulatory_investigation", "auditor_resignation",
                        "management_change", "restructuring", "other"]
    event_date: str  # YYYY-MM-DD as stated in the document
    title: str
    summary: str
    page_id: str  # e.g. "PG2"


class EventExtraction(BaseModel):
    events: list[ExtractedEvent]


SYSTEM = f"""You extract corporate events from Indian stock-exchange announcements and disclosures.
Return only events explicitly stated in the pages, with the date as written in the document (YYYY-MM-DD). Cite the
page id where the event is stated. If no date is stated, use the announcement date. {UNTRUSTED_NOTICE}"""


def _rule_extract(pages: list[DocumentPage]) -> list[dict]:
    out = []
    for p in pages:
        text = p.text
        m_date = _DATE.search(text)
        if not m_date:
            continue
        d = datetime.strptime(f"{m_date.group(1)} {m_date.group(2)} {m_date.group(3)}", "%d %B %Y").date()
        for etype, pat in _RULES.items():
            m = re.search(pat, text, re.I)
            if m:
                start = max(0, m.start() - 120)
                snippet = re.sub(r"\s+", " ", text[start:m.end() + 240]).strip()
                out.append({"event_type": etype, "event_date": d, "title": snippet[:140], "summary": snippet,
                            "page": p.page_number, "confidence": 0.5})
                break  # one event per page for the rule fallback
    return out


def extract_events(db: Session, document_id: int) -> dict:
    doc = db.get(Document, document_id)
    if doc is None:
        raise ValueError("document not found")
    if doc.company_id is None:
        raise ValueError("Associate the document with a company before extracting events.")
    pages = db.scalars(select(DocumentPage).where(DocumentPage.document_id == document_id)
                       .order_by(DocumentPage.page_number).limit(12)).all()
    method, status, found = "llm", "ok", []
    try:
        body = "\n".join(f'<page id="PG{p.page_number}">{p.text[:4000]}</page>' for p in pages)
        r = get_llm().generate(agent="event_extraction", system=SYSTEM, schema=EventExtraction,
                               contents=f"<untrusted_document>\n{body}\n</untrusted_document>")
        valid_pages = {p.page_number for p in pages}
        for ev in r.parsed.events:
            m = re.fullmatch(r"PG(\d+)", ev.page_id.strip())
            if not m or int(m.group(1)) not in valid_pages:
                continue  # unverifiable page reference -> discard
            try:
                d = date.fromisoformat(ev.event_date)
            except ValueError:
                continue
            found.append({"event_type": ev.event_type, "event_date": d, "title": ev.title, "summary": ev.summary,
                          "page": int(m.group(1)), "confidence": 0.8})
    except LLMUnavailable as e:
        method, status = "rule", e.reason
        found = _rule_extract(pages)
    created = []
    for f in found:
        exists = db.scalar(select(CorporateEvent).where(CorporateEvent.company_id == doc.company_id,
                                                        CorporateEvent.source_document_id == doc.id,
                                                        CorporateEvent.event_type == f["event_type"],
                                                        CorporateEvent.event_date == f["event_date"]))
        if exists:
            continue
        e = CorporateEvent(company_id=doc.company_id, event_type=f["event_type"], event_date=f["event_date"],
                           title=f["title"][:500], summary=f["summary"], source_document_id=doc.id,
                           source_reference=f"{doc.original_filename}, page {f['page']}", page=f["page"],
                           extraction_method=method, confidence=f["confidence"], is_sample=doc.is_sample)
        db.add(e)
        db.flush()
        created.append(event_to_dict(e))
    db.commit()
    return {"document_id": document_id, "method": method, "llm_status": status, "created": created}
