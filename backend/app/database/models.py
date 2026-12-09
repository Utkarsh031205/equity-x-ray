"""Relational schema. Every financial number keeps provenance: company, period, statement type, unit,
consolidation basis, data source, extraction timestamp and validation status."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.core.config import get_settings

EMBED_DIM = get_settings().embedding_dim
JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


# ------------------------------------------------------------------------------------------------
# Identity
# ------------------------------------------------------------------------------------------------
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    display_name: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class IndustryGroup(Base):
    __tablename__ = "industry_groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    sector: Mapped[str] = mapped_column(String(128))
    # 'industrial' | 'banking' | 'insurance' — governs which ratios/rules are applicable.
    statement_model: Mapped[str] = mapped_column(String(32), default="industrial")
    description: Mapped[str | None] = mapped_column(Text)
    companies: Mapped[list[Company]] = relationship(back_populates="industry_group")


class Company(Base):
    __tablename__ = "companies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    nse_symbol: Mapped[str | None] = mapped_column(String(32), unique=True)
    bse_code: Mapped[str | None] = mapped_column(String(16), unique=True)
    isin: Mapped[str | None] = mapped_column(String(16), unique=True)
    industry_group_id: Mapped[int | None] = mapped_column(ForeignKey("industry_groups.id"))
    description: Mapped[str | None] = mapped_column(Text)
    website: Mapped[str | None] = mapped_column(String(255))
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    data_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    industry_group: Mapped[IndustryGroup | None] = relationship(back_populates="companies")
    identifiers: Mapped[list[CompanyIdentifier]] = relationship(cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_companies_name_trgm", "name", postgresql_using="gin", postgresql_ops={"name": "gin_trgm_ops"}),
    )


class CompanyIdentifier(Base):
    __tablename__ = "company_identifiers"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    scheme: Mapped[str] = mapped_column(String(16))  # NSE | BSE | ISIN | CIN
    value: Mapped[str] = mapped_column(String(64))
    __table_args__ = (UniqueConstraint("scheme", "value"),)


class PeerRelationship(Base):
    __tablename__ = "peer_relationships"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    peer_company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    basis: Mapped[str] = mapped_column(String(64), default="same_industry_group")
    __table_args__ = (
        UniqueConstraint("company_id", "peer_company_id"),
        CheckConstraint("company_id <> peer_company_id", name="ck_peer_not_self"),
    )


# ------------------------------------------------------------------------------------------------
# Financial data (Layer-1 cache)
# ------------------------------------------------------------------------------------------------
class DataSource(Base):
    __tablename__ = "data_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    # sample | csv_import | json_import | xbrl | manual | pdf_extraction
    source_type: Mapped[str] = mapped_column(String(32))
    reference: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    license_note: Mapped[str | None] = mapped_column(Text)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FinancialStatement(Base):
    __tablename__ = "financial_statements"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    fiscal_year: Mapped[int] = mapped_column(Integer)  # FY2024 = year ending 31-Mar-2024
    period_end: Mapped[date] = mapped_column(Date)
    period_type: Mapped[str] = mapped_column(String(16), default="annual")  # annual | quarterly
    statement_type: Mapped[str] = mapped_column(String(16))  # income | balance | cashflow | notes
    consolidation: Mapped[str] = mapped_column(String(16))  # consolidated | standalone
    currency: Mapped[str] = mapped_column(String(8), default="INR")
    unit: Mapped[str] = mapped_column(String(16), default="INR crore")
    data_source_id: Mapped[int | None] = mapped_column(ForeignKey("data_sources.id"))
    source_reference: Mapped[str | None] = mapped_column(Text)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    content_hash: Mapped[str] = mapped_column(String(64))
    validation_status: Mapped[str] = mapped_column(String(16), default="unvalidated")  # valid|warning|failed
    validation_notes: Mapped[list | None] = mapped_column(JSONType)
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    metrics: Mapped[list[FinancialMetric]] = relationship(back_populates="statement", cascade="all, delete-orphan")
    data_source: Mapped[DataSource | None] = relationship()

    __table_args__ = (
        UniqueConstraint("company_id", "period_end", "period_type", "statement_type", "consolidation",
                         name="uq_statement_identity"),
        CheckConstraint("statement_type in ('income','balance','cashflow','notes')", name="ck_statement_type"),
        CheckConstraint("consolidation in ('consolidated','standalone')", name="ck_consolidation"),
        CheckConstraint("period_type in ('annual','quarterly')", name="ck_period_type"),
    )


class FinancialMetric(Base):
    __tablename__ = "financial_metrics"
    id: Mapped[int] = mapped_column(primary_key=True)
    statement_id: Mapped[int] = mapped_column(ForeignKey("financial_statements.id", ondelete="CASCADE"), index=True)
    metric_code: Mapped[str] = mapped_column(String(64), index=True)
    # NULL means "reported as not available" — never coerced to zero.
    value: Mapped[float | None] = mapped_column(Numeric(20, 4))
    unit: Mapped[str] = mapped_column(String(16), default="INR crore")
    source_reference: Mapped[str | None] = mapped_column(Text)
    statement: Mapped[FinancialStatement] = relationship(back_populates="metrics")
    __table_args__ = (UniqueConstraint("statement_id", "metric_code"),)


class FinancialRatio(Base):
    __tablename__ = "financial_ratios"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    fiscal_year: Mapped[int] = mapped_column(Integer)
    period_end: Mapped[date] = mapped_column(Date)
    consolidation: Mapped[str] = mapped_column(String(16))
    ratio_code: Mapped[str] = mapped_column(String(64))
    value: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(16))
    formula: Mapped[str] = mapped_column(Text)
    inputs: Mapped[dict] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(32))
    note: Mapped[str | None] = mapped_column(Text)
    analysis_version: Mapped[str] = mapped_column(String(32))
    inputs_hash: Mapped[str] = mapped_column(String(64))
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (UniqueConstraint("company_id", "period_end", "consolidation", "ratio_code", name="uq_ratio"),)


# ------------------------------------------------------------------------------------------------
# Findings
# ------------------------------------------------------------------------------------------------
class RedFlag(Base):
    __tablename__ = "red_flags"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    # financial | statistical | ml | peer | governance | data_quality
    category: Mapped[str] = mapped_column(String(32))
    rule_code: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(255))
    severity: Mapped[str] = mapped_column(String(16))
    metric: Mapped[str | None] = mapped_column(String(64))
    current_value: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String(40))
    historical_comparison: Mapped[dict | None] = mapped_column(JSONType)
    methodology: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list] = mapped_column(JSONType)
    fiscal_year: Mapped[int | None] = mapped_column(Integer)
    period_end: Mapped[date | None] = mapped_column(Date)
    consolidation: Mapped[str | None] = mapped_column(String(16))
    source_reference: Mapped[list] = mapped_column(JSONType)
    potential_explanations: Mapped[list] = mapped_column(JSONType)
    recommended_investigation: Mapped[list] = mapped_column(JSONType)
    analysis_version: Mapped[str] = mapped_column(String(32))
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        CheckConstraint("severity in ('informational','low','moderate','high','critical')", name="ck_severity"),
        Index("ix_red_flags_company_severity", "company_id", "severity"),
    )


class CorporateEvent(Base):
    __tablename__ = "corporate_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    event_type: Mapped[str] = mapped_column(String(48))
    event_date: Mapped[date] = mapped_column(Date, index=True)
    title: Mapped[str] = mapped_column(String(500))
    summary: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict | None] = mapped_column(JSONType)
    source_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    source_url: Mapped[str | None] = mapped_column(Text)
    source_reference: Mapped[str | None] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(Integer)
    extraction_method: Mapped[str] = mapped_column(String(16), default="manual")  # curated|manual|rule|llm
    confidence: Mapped[float | None] = mapped_column(Float)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GovernanceRecord(Base):
    __tablename__ = "governance_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    # promoter_holding | promoter_pledge | related_party_transaction | auditor_resignation |
    # auditor_qualification | auditor_appointment | independent_director_resignation |
    # management_change | litigation | regulatory_action | subsidiary
    record_type: Mapped[str] = mapped_column(String(48), index=True)
    event_date: Mapped[date] = mapped_column(Date)
    period_label: Mapped[str | None] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    value: Mapped[float | None] = mapped_column(Float)
    value_unit: Mapped[str | None] = mapped_column(String(32))
    counterparty: Mapped[str | None] = mapped_column(String(255))
    details: Mapped[dict | None] = mapped_column(JSONType)
    source_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    source_url: Mapped[str | None] = mapped_column(Text)
    source_reference: Mapped[str] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(Integer)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Entity(Base):
    """Graph node (Neo4j-ready): company, person, auditor, subsidiary, promoter group."""
    __tablename__ = "entities"
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(255))
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    attributes: Mapped[dict | None] = mapped_column(JSONType)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("entity_type", "name"),)


class EntityRelationship(Base):
    """Graph edge (Neo4j-ready)."""
    __tablename__ = "entity_relationships"
    id: Mapped[int] = mapped_column(primary_key=True)
    from_entity_id: Mapped[int] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    to_entity_id: Mapped[int] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    relationship_type: Mapped[str] = mapped_column(String(48))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    attributes: Mapped[dict | None] = mapped_column(JSONType)
    source_reference: Mapped[str | None] = mapped_column(Text)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)


# ------------------------------------------------------------------------------------------------
# Documents (Layer-3 cache)
# ------------------------------------------------------------------------------------------------
class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), index=True)
    original_filename: Mapped[str] = mapped_column(String(500))
    storage_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    page_count: Mapped[int | None] = mapped_column(Integer)
    # annual_report | quarterly_results | auditor_report | corporate_announcement | financial_disclosure | other
    doc_type: Mapped[str | None] = mapped_column(String(48))
    doc_type_confidence: Mapped[float | None] = mapped_column(Float)
    fiscal_year: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="uploaded")  # uploaded|processing|processed|failed
    error: Mapped[str | None] = mapped_column(Text)
    extraction_summary: Mapped[dict | None] = mapped_column(JSONType)
    embedding_model: Mapped[str | None] = mapped_column(String(64))
    embedded_chunks: Mapped[int] = mapped_column(Integer, default=0)
    pipeline_version: Mapped[str | None] = mapped_column(String(32))
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentPage(Base):
    __tablename__ = "document_pages"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    page_number: Mapped[int] = mapped_column(Integer)  # 1-based, as printed by PDF viewers
    text: Mapped[str] = mapped_column(Text)
    char_count: Mapped[int] = mapped_column(Integer)
    extraction_method: Mapped[str] = mapped_column(String(16))  # text | ocr | ocr_required
    __table_args__ = (UniqueConstraint("document_id", "page_number"),)


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    page_start: Mapped[int] = mapped_column(Integer)
    page_end: Mapped[int] = mapped_column(Integer)
    section_title: Mapped[str | None] = mapped_column(String(500))
    text: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    # Section titles weighted 'A', body 'B' so heading matches rank higher.
    tsv = mapped_column(TSVECTOR, Computed(
        "setweight(to_tsvector('english', coalesce(section_title,'')), 'A') || "
        "setweight(to_tsvector('english', text), 'B')", persisted=True))
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index"),
        Index("ix_document_chunks_tsv", "tsv", postgresql_using="gin"),
    )


class DocumentEmbedding(Base):
    __tablename__ = "document_embeddings"
    id: Mapped[int] = mapped_column(primary_key=True)
    chunk_id: Mapped[int] = mapped_column(ForeignKey("document_chunks.id", ondelete="CASCADE"), index=True)
    model: Mapped[str] = mapped_column(String(64))
    embedding = mapped_column(Vector(EMBED_DIM))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        UniqueConstraint("chunk_id", "model"),
        Index("ix_document_embeddings_hnsw", "embedding", postgresql_using="hnsw",
              postgresql_ops={"embedding": "vector_cosine_ops"}),
    )


class DocumentDisclosure(Base):
    """Deterministically extracted disclosure locations (auditor opinion, contingent liabilities, ...)."""
    __tablename__ = "document_disclosures"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    disclosure_type: Mapped[str] = mapped_column(String(48))
    page_number: Mapped[int] = mapped_column(Integer)
    excerpt: Mapped[str] = mapped_column(Text)
    attributes: Mapped[dict | None] = mapped_column(JSONType)


# ------------------------------------------------------------------------------------------------
# Investigations & agents
# ------------------------------------------------------------------------------------------------
class Investigation(Base):
    __tablename__ = "investigations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    investigation_type: Mapped[str] = mapped_column(String(32))
    question: Mapped[str | None] = mapped_column(Text)
    consolidation: Mapped[str] = mapped_column(String(16), default="consolidated")
    # queued | running | completed | partial | failed | interrupted
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    plan: Mapped[dict | None] = mapped_column(JSONType)
    report: Mapped[dict | None] = mapped_column(JSONType)
    error: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(32))
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    agents: Mapped[list[InvestigationAgent]] = relationship(
        cascade="all, delete-orphan", order_by="InvestigationAgent.sequence")
    findings: Mapped[list[InvestigationFinding]] = relationship(cascade="all, delete-orphan")


class InvestigationAgent(Base):
    __tablename__ = "investigation_agents"
    id: Mapped[int] = mapped_column(primary_key=True)
    investigation_id: Mapped[str] = mapped_column(ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    agent_name: Mapped[str] = mapped_column(String(48))
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    # pending | running | completed | skipped | failed
    status: Mapped[str] = mapped_column(String(16), default="pending")
    stage: Mapped[str | None] = mapped_column(String(255))  # human-readable current step
    # ok | cached | unavailable | error | not_needed
    llm_status: Mapped[str | None] = mapped_column(String(16))
    cache_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    iterations: Mapped[int] = mapped_column(Integer, default=0)
    tools_called: Mapped[list] = mapped_column(JSONType, default=list)
    output: Mapped[dict | None] = mapped_column(JSONType)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("investigation_id", "agent_name"),)


class InvestigationFinding(Base):
    __tablename__ = "investigation_findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    investigation_id: Mapped[str] = mapped_column(ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    agent_name: Mapped[str] = mapped_column(String(48))
    title: Mapped[str] = mapped_column(String(500))
    severity: Mapped[str] = mapped_column(String(16))
    statement: Mapped[str] = mapped_column(Text)
    # 'data' (deterministic evidence) | 'document' (cited passage) | 'interpretation' (LLM reasoning)
    basis: Mapped[str] = mapped_column(String(16))
    evidence_refs: Mapped[list] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentCache(Base):
    """Layer-2 cache: structured agent outputs keyed by evidence fingerprint + model + prompt version."""
    __tablename__ = "agent_cache"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    agent_name: Mapped[str] = mapped_column(String(48))
    cache_key: Mapped[str] = mapped_column(String(64), unique=True)
    evidence_fingerprint: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    analysis_version: Mapped[str] = mapped_column(String(32))
    reporting_period: Mapped[str | None] = mapped_column(String(32))
    output: Mapped[dict] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApiUsageLog(Base):
    __tablename__ = "api_usage_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    model: Mapped[str] = mapped_column(String(64))
    request_kind: Mapped[str] = mapped_column(String(16))  # generate | embed
    agent_name: Mapped[str | None] = mapped_column(String(48))
    investigation_id: Mapped[str | None] = mapped_column(String(36), index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    # success | error | rate_limited | budget_exceeded | timeout | not_configured
    status: Mapped[str] = mapped_column(String(24))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    thoughts_tokens: Mapped[int | None] = mapped_column(Integer)
    total_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error_type: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)


class WatchlistItem(Base):
    """User-curated watchlist (single-user deployment)."""
    __tablename__ = "watchlist_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), unique=True)
    note: Mapped[str | None] = mapped_column(String(500))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    role: Mapped[str] = mapped_column(String(16))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    tool_calls: Mapped[list | None] = mapped_column(JSONType)
    citations: Mapped[list | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
