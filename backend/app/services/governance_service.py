"""Corporate-governance analytics over disclosed records. Deterministic; every finding links to its disclosure."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.anomaly_detection.findings import Finding
from app.database.models import Company, CorporateEvent, Entity, EntityRelationship, GovernanceRecord

GOV_THRESHOLDS = {
    "promoter_holding_drop_pp": (5.0, "Promoter stake down ≥5 pp within three years."),
    "pledge_moderate_pct": (20.0, "Pledged/encumbered share above 20% of promoter holding."),
    "pledge_high_pct": (50.0, "SEBI SAST Reg. 31(1) (2019 amendment) requires promoters to disclose reasons when "
                              "encumbrance exceeds 50% of their holding or 20% of share capital."),
    "id_resignations_12m": (2, "Two or more independent-director resignations within 12 months."),
    "cfo_changes_24m": (2, "Two or more CFO changes within 24 months."),
}


def _src(r: GovernanceRecord) -> dict:
    return {"governance_record_id": r.id, "record_type": r.record_type, "date": r.event_date.isoformat(),
            "source_reference": r.source_reference, "source_url": r.source_url,
            "document_id": r.source_document_id, "page": r.page, "is_sample": r.is_sample}


def _fy(d: date) -> int:
    return d.year + 1 if d.month > 3 else d.year


def _f(code, title, sev, recs: list[GovernanceRecord], methodology, explanations, investigate, metric=None,
       value=None, unit=None, history=None) -> Finding:
    last = max(recs, key=lambda r: r.event_date)
    return Finding(rule_code=code, category="governance", title=title, severity=sev, metric=metric,
                   current_value=value, unit=unit, methodology=methodology, fiscal_year=_fy(last.event_date),
                   period_end=last.event_date, historical_comparison=history or {},
                   evidence=[{"label": r.title, "date": r.event_date.isoformat(), "value": r.value,
                              "unit": r.value_unit, "counterparty": r.counterparty, "description": r.description}
                             for r in recs],
                   source_reference=[_src(r) for r in recs], potential_explanations=explanations,
                   recommended_investigation=investigate)


def governance_findings(db: Session, company_id: int) -> list[Finding]:
    recs = db.scalars(select(GovernanceRecord).where(GovernanceRecord.company_id == company_id)
                      .order_by(GovernanceRecord.event_date)).all()
    by = lambda t: [r for r in recs if r.record_type == t]  # noqa: E731
    out: list[Finding] = []

    hold = [r for r in by("promoter_holding") if r.value is not None]
    if len(hold) >= 2:
        latest = hold[-1]
        window = [r for r in hold if r.event_date >= latest.event_date - timedelta(days=3 * 366)]
        drop = window[0].value - latest.value
        if drop >= GOV_THRESHOLDS["promoter_holding_drop_pp"][0]:
            out.append(_f("promoter_holding_decline", f"Promoter holding fell {drop:.1f} pp in three years",
                          "high" if drop >= 10 else "moderate", window,
                          GOV_THRESHOLDS["promoter_holding_drop_pp"][1],
                          ["Stake sale to fund other ventures or meet minimum public shareholding norms.",
                           "Invocation of pledged shares by lenders."],
                          ["Check whether the decline coincides with pledge invocations.",
                           "Look for bulk/block deal disclosures."], metric="promoter_holding",
                          value=latest.value, unit="%",
                          history={"promoter_holding": {r.period_label: r.value for r in window}}))

    pledges = [r for r in by("promoter_pledge") if r.value is not None]
    if pledges:
        latest = pledges[-1]
        prev = pledges[-2] if len(pledges) > 1 else None
        if latest.value > GOV_THRESHOLDS["pledge_moderate_pct"][0]:
            sev = "high" if latest.value > GOV_THRESHOLDS["pledge_high_pct"][0] else "moderate"
            if prev and latest.value - prev.value >= 10 and sev == "moderate":
                sev = "high"
            out.append(_f("promoter_pledge", f"{latest.value:.1f}% of promoter holding is pledged/encumbered",
                          sev, pledges[-4:], GOV_THRESHOLDS["pledge_moderate_pct"][1] + " "
                          + GOV_THRESHOLDS["pledge_high_pct"][1],
                          ["Promoters borrowing against shares for personal or group funding needs."],
                          ["Lender identity and margin-call triggers; purpose of the borrowing."],
                          metric="promoter_pledge", value=latest.value, unit="% of promoter holding",
                          history={"pledge": {r.period_label: r.value for r in pledges}}))

    quals = by("auditor_qualification")
    for q in quals:
        modified = not (q.details or {}).get("opinion") == "unmodified"
        out.append(_f("auditor_qualification",
                      ("Modified audit opinion: " if modified else "Emphasis of matter: ") + q.title,
                      "high" if modified else "moderate", [q],
                      "A qualified/adverse/disclaimer opinion is a modified opinion under SA 705; an emphasis of "
                      "matter (SA 706) draws attention without modifying the opinion.",
                      ["Genuine uncertainty over a specific balance that management expects to resolve."],
                      ["Read the basis-for-opinion paragraph and management's response in the Board's report."]))

    for res in by("auditor_resignation"):
        related = [q for q in quals if abs((q.event_date - res.event_date).days) <= 730]
        out.append(_f("auditor_resignation", "Statutory auditor resigned before completing the term",
                      "critical" if related else "high", [res, *related],
                      "Mid-term auditor resignations require detailed reasons under SEBI's October 2019 circular; "
                      "escalated to critical when an audit qualification was issued within 24 months.",
                      ["Fee disputes or independence conflicts.", "Rotation timing or a firm-level restructuring."],
                      ["Read the resignation letter filed with the exchange and the audit committee's comments.",
                       "Check whether the reasons mention non-receipt of information."]))

    ids = by("independent_director_resignation")
    for i, r in enumerate(ids):
        cluster = [x for x in ids if timedelta(0) <= r.event_date - x.event_date <= timedelta(days=365)]
        if len(cluster) >= GOV_THRESHOLDS["id_resignations_12m"][0] and r is cluster[-1]:
            out.append(_f("independent_director_exits", f"{len(cluster)} independent directors resigned within 12 months",
                          "moderate", cluster, GOV_THRESHOLDS["id_resignations_12m"][1],
                          ["Board refresh or personal commitments."],
                          ["Read resignation letters for stated reasons; check for audit-committee members."]))

    cfo = [r for r in by("management_change") if "cfo" in (r.title or "").lower()]
    for r in cfo:
        cluster = [x for x in cfo if timedelta(0) <= r.event_date - x.event_date <= timedelta(days=730)]
        if len(cluster) >= GOV_THRESHOLDS["cfo_changes_24m"][0] and r is cluster[-1]:
            out.append(_f("cfo_turnover", f"{len(cluster)} CFO changes within 24 months", "moderate", cluster,
                          GOV_THRESHOLDS["cfo_changes_24m"][1], ["Career moves or organisational restructuring."],
                          ["Check whether exits coincide with audit issues or results delays."]))

    for r in by("regulatory_action"):
        out.append(_f("regulatory_action", r.title, "moderate", [r], "Disclosed regulatory action.",
                      ["Routine inspection observations that are remediated."],
                      ["Track remediation status and revenue exposure of the affected facility."]))
    for r in by("litigation"):
        out.append(_f("litigation", r.title, "low", [r], "Disclosed litigation/claim.",
                      ["Claims frequently settle below the claimed amount."],
                      ["Compare the claim with net worth and the contingent-liability note."],
                      metric="claim_value", value=r.value, unit=r.value_unit))
    for r in by("related_party_transaction"):
        out.append(_f("material_rpt_approval", r.title, "informational", [r],
                      "Material RPT approvals under SEBI LODR Reg. 23 are disclosed for context.",
                      ["Operational dependence on a group entity."],
                      ["Assess pricing basis and whether minority shareholders approved it."],
                      metric="rpt_value", value=r.value, unit=r.value_unit))
    for f in out:
        f.consolidation = None
    return out


def timeline(db: Session, company_id: int) -> list[dict]:
    items = []
    for r in db.scalars(select(GovernanceRecord).where(GovernanceRecord.company_id == company_id)):
        if r.record_type in ("promoter_holding", "promoter_pledge"):
            continue  # periodic series shown as charts, not timeline events
        items.append({"kind": "governance", "type": r.record_type, "date": r.event_date.isoformat(),
                      "title": r.title, "description": r.description, "counterparty": r.counterparty,
                      "source": _src(r), "is_sample": r.is_sample})
    for e in db.scalars(select(CorporateEvent).where(CorporateEvent.company_id == company_id)):
        items.append({"kind": "event", "type": e.event_type, "date": e.event_date.isoformat(), "title": e.title,
                      "description": e.summary, "counterparty": None,
                      "source": {"event_id": e.id, "source_reference": e.source_reference, "source_url": e.source_url,
                                 "document_id": e.source_document_id, "page": e.page,
                                 "extraction_method": e.extraction_method, "is_sample": e.is_sample},
                      "is_sample": e.is_sample})
    return sorted(items, key=lambda x: x["date"], reverse=True)


def series(db: Session, company_id: int) -> dict:
    out = {}
    for t in ("promoter_holding", "promoter_pledge"):
        out[t] = [{"period": r.period_label, "date": r.event_date.isoformat(), "value": r.value,
                   "source_reference": r.source_reference}
                  for r in db.scalars(select(GovernanceRecord).where(
                      GovernanceRecord.company_id == company_id, GovernanceRecord.record_type == t)
                      .order_by(GovernanceRecord.event_date))]
    return out


def entity_graph(db: Session, company_id: int) -> dict:
    """Node/edge export (Neo4j-ready) around a company's entity."""
    company = db.get(Company, company_id)
    root = db.scalar(select(Entity).where(Entity.company_id == company_id, Entity.entity_type == "company"))
    if root is None:
        return {"nodes": [], "edges": []}
    edges = db.scalars(select(EntityRelationship).where(
        (EntityRelationship.from_entity_id == root.id) | (EntityRelationship.to_entity_id == root.id))).all()
    ids = {root.id} | {e.from_entity_id for e in edges} | {e.to_entity_id for e in edges}
    nodes = db.scalars(select(Entity).where(Entity.id.in_(ids))).all()
    return {"company": company.name if company else None,
            "nodes": [{"id": n.id, "type": n.entity_type, "name": n.name, "is_sample": n.is_sample} for n in nodes],
            "edges": [{"from": e.from_entity_id, "to": e.to_entity_id, "type": e.relationship_type,
                       "start": e.start_date.isoformat() if e.start_date else None,
                       "end": e.end_date.isoformat() if e.end_date else None,
                       "source_reference": e.source_reference} for e in edges]}
