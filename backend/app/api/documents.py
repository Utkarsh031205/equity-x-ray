from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import read_upload
from app.core.config import get_settings
from app.database.models import Company, Document, DocumentChunk, DocumentDisclosure, DocumentPage
from app.database.session import SessionLocal, get_db
from app.document_intelligence.analysis import DOC_TYPES
from app.document_intelligence.extraction import InvalidDocument
from app.document_intelligence.pipeline import document_to_dict, embed_document, ingest_pdf
from app.document_intelligence.qa import answer_question
from app.services import events_service

router = APIRouter(prefix="/api/documents", tags=["documents"])


def _embed_in_background(doc_id: int) -> None:
    db = SessionLocal()
    try:
        doc = db.get(Document, doc_id)
        if doc:
            embed_document(db, doc)
            db.commit()
    finally:
        db.close()


@router.get("")
def list_documents(company_id: int | None = None, db: Session = Depends(get_db)):
    q = select(Document, Company).outerjoin(Company)
    if company_id:
        q = q.where(Document.company_id == company_id)
    rows = db.execute(q.order_by(Document.uploaded_at.desc())).all()
    return {"documents": [{**document_to_dict(d), "company_name": c.name if c else None} for d, c in rows],
            "doc_types": list(DOC_TYPES)}


@router.post("")
async def upload(background: BackgroundTasks, file: UploadFile = File(...), company_id: int | None = Form(None),
                 doc_type: str | None = Form(None), db: Session = Depends(get_db)):
    if doc_type and doc_type not in DOC_TYPES:
        raise HTTPException(422, f"doc_type must be one of {DOC_TYPES}")
    if company_id is not None and db.get(Company, company_id) is None:
        raise HTTPException(404, "Company not found")
    data = await read_upload(file)
    try:
        doc, cached = ingest_pdf(db, data, file.filename or "upload.pdf", company_id=company_id, doc_type=doc_type,
                                 embed=False)
        db.commit()
    except InvalidDocument as e:
        db.rollback()
        raise HTTPException(422, str(e)) from e
    background.add_task(_embed_in_background, doc.id)
    return {"document": document_to_dict(doc), "cached": cached,
            "embedding": "queued" if get_settings().gemini_configured else
            "skipped (GEMINI_API_KEY not set; lexical search still works)"}


@router.get("/{doc_id}")
def get_document(doc_id: int, db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if d is None:
        raise HTTPException(404, "Document not found")
    disc = db.scalars(select(DocumentDisclosure).where(DocumentDisclosure.document_id == doc_id)
                      .order_by(DocumentDisclosure.page_number)).all()
    chunks = db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc_id)
                        .order_by(DocumentChunk.chunk_index)).all()
    sections = []
    for c in chunks:
        if c.section_title and (not sections or sections[-1]["title"] != c.section_title):
            sections.append({"title": c.section_title, "page": c.page_start})
    return {**document_to_dict(d), "company_name": d.company_id and db.get(Company, d.company_id).name,
            "disclosures": [{"type": x.disclosure_type, "page": x.page_number, "excerpt": x.excerpt,
                             "attributes": x.attributes} for x in disc],
            "sections": sections[:200]}


@router.get("/{doc_id}/pages/{page}")
def get_page(doc_id: int, page: int, db: Session = Depends(get_db)):
    p = db.scalar(select(DocumentPage).where(DocumentPage.document_id == doc_id, DocumentPage.page_number == page))
    if p is None:
        raise HTTPException(404, "Page not found")
    return {"document_id": doc_id, "page": page, "text": p.text, "extraction_method": p.extraction_method}


@router.get("/{doc_id}/file")
def get_file(doc_id: int, db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if d is None:
        raise HTTPException(404, "Document not found")
    path = Path(d.storage_path).resolve()
    if get_settings().upload_dir.resolve() not in path.parents or not path.exists():
        raise HTTPException(404, "File not available")
    # inline so the viewer can embed it; the "Original PDF" link still lets the browser save it
    return FileResponse(path, media_type="application/pdf", filename=d.original_filename,
                        content_disposition_type="inline")


@router.post("/{doc_id}/embed")
def embed(doc_id: int, db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if d is None:
        raise HTTPException(404, "Document not found")
    n = embed_document(db, d)
    db.commit()
    return {"embedded": n, "document": document_to_dict(d)}


@router.post("/{doc_id}/extract-events")
def extract_events(doc_id: int, db: Session = Depends(get_db)):
    try:
        return events_service.extract_events(db, doc_id)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    company_id: int | None = None
    document_ids: list[int] | None = None


@router.post("/ask")
def ask(req: AskRequest, db: Session = Depends(get_db)):
    return answer_question(db, req.question, company_id=req.company_id, document_ids=req.document_ids)
