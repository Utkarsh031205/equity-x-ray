"""Upload → validate → extract → classify → disclosures → chunk → (embed) → persist. Cached by sha256."""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.database.models import Document, DocumentChunk, DocumentDisclosure, DocumentEmbedding, DocumentPage
from app.document_intelligence.analysis import chunk_pages, classify, detect_fiscal_year, find_disclosures
from app.document_intelligence.extraction import extract_pages, validate_pdf
from app.llm.gemini_client import LLMUnavailable, get_llm

log = get_logger(__name__)
PIPELINE_VERSION = "doc-1.1.1"  # bump when extraction/chunking changes


def ingest_pdf(db: Session, data: bytes, filename: str, company_id: int | None = None,
               doc_type: str | None = None, is_sample: bool = False, embed: bool = True) -> tuple[Document, bool]:
    """Returns (document, was_cached). An identical file that was already processed is not reprocessed."""
    s = get_settings()
    sha = hashlib.sha256(data).hexdigest()
    existing = db.scalar(select(Document).where(Document.sha256 == sha))
    if existing is not None and existing.status == "processed" and existing.pipeline_version == PIPELINE_VERSION:
        if company_id and existing.company_id is None:
            existing.company_id = company_id
        if embed:
            embed_document(db, existing)
        return existing, True

    pages_count = validate_pdf(data, s.max_upload_mb * 1024 * 1024, s.max_pdf_pages)
    path = s.upload_dir / f"{sha}.pdf"
    if not path.exists():
        path.write_bytes(data)
    doc = existing or Document(sha256=sha)
    doc.original_filename = Path(filename).name[:500]
    doc.storage_path, doc.size_bytes, doc.page_count = str(path), len(data), pages_count
    doc.company_id = company_id or doc.company_id
    doc.status, doc.error, doc.is_sample = "processing", None, is_sample
    if existing is None:
        db.add(doc)
    db.flush()
    try:
        _process(db, doc, data, doc_type)
    except Exception as e:
        doc.status, doc.error = "failed", str(e)[:2000]
        db.flush()
        raise
    if embed:
        embed_document(db, doc)
    return doc, False


def _process(db: Session, doc: Document, data: bytes, doc_type: str | None) -> None:
    for model in (DocumentDisclosure, DocumentChunk, DocumentPage):
        db.query(model).filter(model.document_id == doc.id).delete()
    pages = extract_pages(data)
    for p in pages:
        db.add(DocumentPage(document_id=doc.id, page_number=p.page_number, text=p.text,
                            char_count=len(p.text), extraction_method=p.method))
    dtype, conf = classify(pages)
    doc.doc_type, doc.doc_type_confidence = (doc_type, 1.0) if doc_type else (dtype, conf)
    doc.fiscal_year = detect_fiscal_year(pages)
    for d in find_disclosures(pages):
        db.add(DocumentDisclosure(document_id=doc.id, disclosure_type=d.disclosure_type,
                                  page_number=d.page_number, excerpt=d.excerpt, attributes=d.attributes))
    chunks = chunk_pages(pages)
    for c in chunks:
        db.add(DocumentChunk(document_id=doc.id, chunk_index=c.chunk_index, page_start=c.page_start,
                             page_end=c.page_end, section_title=(c.section_title or "")[:500] or None, text=c.text,
                             content_hash=c.content_hash))
    methods = {}
    for p in pages:
        methods[p.method] = methods.get(p.method, 0) + 1
    doc.extraction_summary = {"pages_by_method": methods, "chunks": len(chunks),
                              "ocr_required_pages": [p.page_number for p in pages if p.method == "ocr_required"]}
    doc.status, doc.pipeline_version = "processed", PIPELINE_VERSION
    doc.processed_at = datetime.now(UTC)
    db.flush()


def embed_document(db: Session, doc: Document) -> int:
    """Embed chunks lacking an embedding for the configured model. Returns number embedded (0 if unavailable)."""
    llm = get_llm()
    if not llm.available:
        return 0
    model = llm.embedding_model
    done = set(db.scalars(select(DocumentEmbedding.chunk_id).join(DocumentChunk).where(
        DocumentChunk.document_id == doc.id, DocumentEmbedding.model == model)))
    todo = [c for c in db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc.id)
                                  .order_by(DocumentChunk.chunk_index)) if c.id not in done]
    if not todo:
        return 0
    try:
        vecs = llm.embed([(c.section_title + "\n" if c.section_title else "") + c.text for c in todo],
                         task_type="RETRIEVAL_DOCUMENT", agent="document_embedding")
    except LLMUnavailable as e:
        log.warning("Embeddings skipped for document %s: %s (lexical search still works)", doc.id, e.reason)
        return 0
    for c, v in zip(todo, vecs):
        db.add(DocumentEmbedding(chunk_id=c.id, model=model, embedding=v))
    doc.embedding_model = model
    doc.embedded_chunks = len(done) + len(todo)
    db.flush()
    return len(todo)


def document_to_dict(d: Document) -> dict:
    return {"id": d.id, "company_id": d.company_id, "filename": d.original_filename, "sha256": d.sha256,
            "size_bytes": d.size_bytes, "page_count": d.page_count, "doc_type": d.doc_type,
            "doc_type_confidence": d.doc_type_confidence, "fiscal_year": d.fiscal_year, "status": d.status,
            "error": d.error, "extraction_summary": d.extraction_summary, "embedding_model": d.embedding_model,
            "embedded_chunks": d.embedded_chunks, "is_sample": d.is_sample,
            "uploaded_at": d.uploaded_at.isoformat(),
            "processed_at": d.processed_at.isoformat() if d.processed_at else None}
