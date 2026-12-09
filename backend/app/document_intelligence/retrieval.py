"""Hybrid retrieval: Postgres full-text (always available) + pgvector cosine (when embeddings exist),
fused with Reciprocal Rank Fusion. Page numbers always come from the database, never from the LLM."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from sqlalchemy import case, func, select, text
from sqlalchemy.orm import Session

from app.database.models import Company, Document, DocumentChunk, DocumentEmbedding
from app.llm.gemini_client import LLMUnavailable, get_llm

RRF_K = 60
_STOP = {"what", "which", "why", "how", "did", "does", "the", "and", "are", "was", "were", "has", "have", "any",
         "this", "that", "with", "for", "from", "company", "company's", "its", "about", "there", "explain"}


@dataclass
class Passage:
    chunk_id: int
    document_id: int
    document_name: str
    doc_type: str | None
    fiscal_year: int | None
    company_id: int | None
    company_name: str | None
    page: int
    section: str | None
    text: str
    score: float
    methods: list[str]
    is_sample: bool

    def to_dict(self) -> dict:
        return asdict(self)


def _terms(q: str) -> list[str]:
    words = [w for w in re.findall(r"[a-zA-Z][a-zA-Z0-9]{2,}", q.lower()) if w not in _STOP]
    return list(dict.fromkeys(words))[:16]


def _filters(stmt, company_id, document_ids, doc_types):
    if company_id is not None:
        stmt = stmt.where(Document.company_id == company_id)
    if document_ids:
        stmt = stmt.where(Document.id.in_(document_ids))
    if doc_types:
        stmt = stmt.where(Document.doc_type.in_(doc_types))
    return stmt.where(Document.status == "processed")


def search(db: Session, query: str, *, company_id: int | None = None, document_ids: list[int] | None = None,
           doc_types: list[str] | None = None, k: int = 8, use_vectors: bool = True,
           investigation_id: str | None = None, agent: str | None = None) -> list[Passage]:
    ranked: dict[int, float] = {}
    methods: dict[int, list[str]] = {}

    terms = _terms(query)
    if terms:
        # Coordination ranking: chunks matching more *distinct* query terms first, then ts_rank_cd.
        q = func.to_tsquery("english", " | ".join(terms))
        coverage = sum(case((DocumentChunk.tsv.op("@@")(func.plainto_tsquery("english", t)), 1), else_=0)
                       for t in terms)
        stmt = (select(DocumentChunk.id, coverage.label("cov"), func.ts_rank_cd(DocumentChunk.tsv, q).label("r"))
                .join(Document, Document.id == DocumentChunk.document_id)
                .where(DocumentChunk.tsv.op("@@")(q)))
        stmt = _filters(stmt, company_id, document_ids, doc_types).order_by(
            text("cov DESC"), text("r DESC")).limit(k * 3)
        for rank, (cid, _cov, _r) in enumerate(db.execute(stmt).all()):
            ranked[cid] = ranked.get(cid, 0) + 1 / (RRF_K + rank + 1)
            methods.setdefault(cid, []).append("lexical")

    llm = get_llm()
    if use_vectors and llm.available:
        has_vec = db.scalar(select(func.count(DocumentEmbedding.id)).where(DocumentEmbedding.model == llm.embedding_model))
        if has_vec:
            try:
                qv = llm.embed([query], task_type="RETRIEVAL_QUERY", agent=agent or "retrieval",
                               investigation_id=investigation_id)[0]
                dist = DocumentEmbedding.embedding.cosine_distance(qv)
                stmt = (select(DocumentChunk.id, dist.label("d")).join(DocumentEmbedding,
                                                                         DocumentEmbedding.chunk_id == DocumentChunk.id)
                        .join(Document, Document.id == DocumentChunk.document_id)
                        .where(DocumentEmbedding.model == llm.embedding_model))
                stmt = _filters(stmt, company_id, document_ids, doc_types).order_by(dist).limit(k * 3)
                for rank, (cid, _d) in enumerate(db.execute(stmt).all()):
                    ranked[cid] = ranked.get(cid, 0) + 1 / (RRF_K + rank + 1)
                    methods.setdefault(cid, []).append("semantic")
            except LLMUnavailable:
                pass  # lexical results still stand

    top = sorted(ranked.items(), key=lambda kv: -kv[1])[:k]
    if not top:
        return []
    rows = {c.id: (c, d, co) for c, d, co in db.execute(
        select(DocumentChunk, Document, Company).join(Document, Document.id == DocumentChunk.document_id)
        .outerjoin(Company, Company.id == Document.company_id)
        .where(DocumentChunk.id.in_([cid for cid, _ in top]))).all()}
    out = []
    for cid, score in top:
        c, d, co = rows[cid]
        out.append(Passage(c.id, d.id, d.original_filename, d.doc_type, d.fiscal_year, d.company_id,
                           co.name if co else None, c.page_start, c.section_title, c.text, round(score, 5),
                           methods[cid], d.is_sample))
    return out
