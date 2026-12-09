"""Seed the SAMPLE (fictional) dataset. Idempotent: re-running skips unchanged statements via content hashes.

    uv run python -m app.ingestion.seed
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.logging import configure_logging, get_logger
from app.database.init_db import init_db
from app.database.models import (
    Company,
    CompanyIdentifier,
    CorporateEvent,
    DataSource,
    Entity,
    EntityRelationship,
    GovernanceRecord,
    IndustryGroup,
    PeerRelationship,
)
from app.database.session import session_scope
from app.ingestion import demo_data as dd
from app.services.financial_service import compute_and_store_ratios, upsert_period
from app.services.redflag_service import run_detection

log = get_logger(__name__)


def _sample_source(db: Session) -> DataSource:
    src = db.scalar(select(DataSource).where(DataSource.source_type == "sample"))
    if src is None:
        src = DataSource(name="EquityX-Ray synthetic sample generator", source_type="sample",
                         reference="app/ingestion/demo_data.py", license_note="Synthetic; no third-party data.")
        db.add(src)
        db.flush()
    return src


def _entity(db: Session, etype: str, name: str, company_id: int | None = None) -> Entity:
    e = db.scalar(select(Entity).where(Entity.entity_type == etype, Entity.name == name))
    if e is None:
        e = Entity(entity_type=etype, name=name, company_id=company_id, is_sample=True)
        db.add(e)
        db.flush()
    return e


def seed_groups(db: Session) -> dict[str, IndustryGroup]:
    out = {}
    for g in dd.INDUSTRY_GROUPS:
        row = db.scalar(select(IndustryGroup).where(IndustryGroup.code == g["code"]))
        if row is None:
            row = IndustryGroup(code=g["code"])
            db.add(row)
        row.name, row.sector = g["name"], g["sector"]
        row.statement_model = g.get("statement_model", "industrial")
        out[g["code"]] = row
    db.flush()
    return out


def seed_company(db: Session, p: dd.Profile, groups: dict[str, IndustryGroup], src: DataSource) -> Company:
    c = db.scalar(select(Company).where(Company.nse_symbol == p.symbol))
    if c is None:
        c = Company(nse_symbol=p.symbol)
        db.add(c)
    c.name, c.description, c.is_sample, c.data_note = p.name, p.description, True, dd.SAMPLE_NOTE
    c.industry_group = groups[p.group]
    db.flush()
    if not db.scalar(select(CompanyIdentifier).where(CompanyIdentifier.scheme == "NSE",
                                                     CompanyIdentifier.value == p.symbol)):
        db.add(CompanyIdentifier(company_id=c.id, scheme="NSE", value=p.symbol))

    bases = [("consolidated", 1.0)] + ([("standalone", 0.82)] if p.standalone else [])
    for consolidation, scale in bases:
        for fy, metrics in dd.simulate(p, scale).items():
            upsert_period(db, c, fiscal_year=fy, period_end=dd.period_end(fy), consolidation=consolidation,
                          metrics=metrics, source=src, is_sample=True,
                          source_reference=f"SAMPLE {consolidation} statements FY{fy} (synthetic)")

    # governance, events and entity graph are replaced wholesale (curated sample content)
    db.execute(delete(GovernanceRecord).where(GovernanceRecord.company_id == c.id, GovernanceRecord.is_sample))
    db.execute(delete(CorporateEvent).where(CorporateEvent.company_id == c.id, CorporateEvent.is_sample))
    for r in dd.governance_records(p):
        db.add(GovernanceRecord(company_id=c.id, is_sample=True, **r))
    for e in dd.corporate_events(p):
        db.add(CorporateEvent(company_id=c.id, is_sample=True, extraction_method="curated", **e))

    node = _entity(db, "company", p.name, c.id)
    db.execute(delete(EntityRelationship).where(
        (EntityRelationship.from_entity_id == node.id) | (EntityRelationship.to_entity_id == node.id),
        EntityRelationship.is_sample))
    auditor = _entity(db, "auditor", f"{p.name.split()[0]} Audit Partners LLP (fictional)")
    end = date(2025, 1, 14) if p.symbol == "DEMO-SHIL" else None
    db.add(EntityRelationship(from_entity_id=auditor.id, to_entity_id=node.id, relationship_type="auditor_of",
                              start_date=date(2017, 9, 25), end_date=end, is_sample=True,
                              source_reference="SAMPLE AGM notice"))
    promoter = _entity(db, "promoter_group", f"{p.name.split()[0]} Holdings Pvt Ltd (fictional)")
    db.add(EntityRelationship(from_entity_id=promoter.id, to_entity_id=node.id, relationship_type="promoter_of",
                              is_sample=True, source_reference="SAMPLE shareholding pattern"))
    if p.symbol == "DEMO-SHIL":
        spv = _entity(db, "subsidiary", "Shilaroop Tollways Pvt Ltd (fictional)")
        db.add(EntityRelationship(from_entity_id=spv.id, to_entity_id=node.id, relationship_type="subsidiary_of",
                                  start_date=date(2022, 4, 1), is_sample=True, source_reference="SAMPLE AOC-1"))
        db.add(EntityRelationship(from_entity_id=promoter.id, to_entity_id=node.id,
                                  relationship_type="related_party_of", start_date=date(2023, 4, 1),
                                  attributes={"nature": "EPC sub-contracting"}, is_sample=True,
                                  source_reference="SAMPLE AGM notice FY2024, item 7"))
    return c


def seed_peers(db: Session) -> None:
    companies = db.scalars(select(Company)).all()
    for c in companies:
        for other in companies:
            if other.id != c.id and c.industry_group_id and other.industry_group_id == c.industry_group_id:
                if not db.scalar(select(PeerRelationship).where(PeerRelationship.company_id == c.id,
                                                                PeerRelationship.peer_company_id == other.id)):
                    db.add(PeerRelationship(company_id=c.id, peer_company_id=other.id))


def seed(with_documents: bool = True) -> dict:
    init_db()
    with session_scope() as db:
        groups = seed_groups(db)
        src = _sample_source(db)
        companies = [seed_company(db, p, groups, src) for p in dd.PROFILES]
        seed_peers(db)
        db.flush()
        for c in companies:
            for cons in ("consolidated", "standalone"):
                compute_and_store_ratios(db, c.id, cons)
        det = run_detection(db)
    log.info("Seeded %d sample companies; %d findings", len(dd.PROFILES), det["findings"])
    docs = None
    if with_documents:
        from app.ingestion.sample_documents import seed_sample_documents
        docs = seed_sample_documents()
    return {"companies": len(dd.PROFILES), "detection": det, "documents": docs}


if __name__ == "__main__":
    import sys
    configure_logging()
    print(seed(with_documents="--no-docs" not in sys.argv))
