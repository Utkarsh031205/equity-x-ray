"""Peer-group anomaly detection on a common reporting period and consolidation basis."""
from __future__ import annotations

import numpy as np

from app.anomaly_detection.findings import Finding, collect_sources, evidence_item
from app.anomaly_detection.statistical import modified_z
from app.anomaly_detection.thresholds import t
from app.financial_engine.calculator import Calculator

# metric -> (adverse direction, comparison style)
PEER_METRICS = {
    "dso": ("high", "ratio"),
    "dio": ("high", "ratio"),
    "debt_to_equity": ("high", "ratio"),
    "ocf_to_net_profit": ("low", "ratio"),
    "ebitda_margin": ("low", "gap"),
    "roce": ("low", "gap"),
    "receivables_growth": ("high", "gap"),
}


def common_fiscal_year(calcs: dict[int, Calculator]) -> int | None:
    sets = [set(c.fin.years) for c in calcs.values() if c.fin.years]
    if not sets:
        return None
    common = set.intersection(*sets)
    return max(common) if common else None


def peer_findings(company_id: int, calcs: dict[int, Calculator], names: dict[int, str],
                  group_name: str) -> tuple[list[Finding], dict]:
    """Compare `company_id` with the other members of `calcs` (same industry group)."""
    meta: dict = {"group": group_name, "peers": [names[i] for i in calcs if i != company_id]}
    if len(calcs) - 1 < t("min_peers"):
        meta["skipped"] = f"Need ≥{int(t('min_peers'))} peers in the industry group."
        return [], meta
    fy = common_fiscal_year(calcs)
    meta["fiscal_year"] = fy
    if fy is None:
        meta["skipped"] = "No common reporting period across the peer group."
        return [], meta
    c = calcs[company_id]
    out: list[Finding] = []
    for code, (direction, style) in PEER_METRICS.items():
        r = c.compute(code, fy)
        if not r.usable:
            continue
        peer_vals = {names[i]: pc.compute(code, fy).value for i, pc in calcs.items()
                     if i != company_id and pc.compute(code, fy).usable}
        if len(peer_vals) < t("min_peers"):
            continue
        med = float(np.median(list(peer_vals.values())))
        x = r.value
        flagged, sev, how = False, "low", ""
        if style == "ratio" and med > 0:
            factor = x / med if direction == "high" else (med / x if x > 0 else float("inf"))
            if code == "debt_to_equity" and med < 0.1:
                continue  # near-debt-free peer group: ratio comparisons are unstable
            if factor >= t("peer_ratio_adverse"):
                flagged, how = True, f"{factor:.2f}x {'above' if direction == 'high' else 'below'} the peer median"
                sev = "moderate" if factor >= 2.5 else "low"
        elif style == "gap":
            gap = (x - med) if direction == "high" else (med - x)
            if gap >= t("peer_margin_gap_pp"):
                flagged, how = True, f"{gap:.1f} pp {'above' if direction == 'high' else 'below'} the peer median"
                sev = "moderate" if gap >= 2 * t("peer_margin_gap_pp") else "low"
        if not flagged:
            continue
        z = modified_z(list(peer_vals.values()), x) if len(peer_vals) >= 5 else None
        out.append(Finding(
            rule_code=f"peer_{code}", category="peer", title=f"{r.label} is an outlier versus {group_name} peers",
            severity=sev, metric=code, current_value=round(x, 4), unit=r.unit,
            methodology=(f"Compared on FY{fy} ({c.fin.consolidation}) — the latest period reported by every company "
                         f"in the group. Value is {how} ({med:,.2f}). Ratio rule: ≥{t('peer_ratio_adverse')}x; "
                         f"margin/return gap rule: ≥{t('peer_margin_gap_pp'):.0f} pp."
                         + (f" Peer modified z = {z:.2f}." if z is not None else " Too few peers for a z-score.")),
            fiscal_year=fy, period_end=c.fin.period_end(fy),
            historical_comparison={"peer_median": round(med, 4),
                                   "peers": {k: round(v, 4) for k, v in peer_vals.items()},
                                   "company": round(x, 4)},
            evidence=[evidence_item(r)], source_reference=collect_sources(c, [r]),
            potential_explanations=["Different business mix or customer segment than peers.",
                                    "Peer group is small or heterogeneous; differences may be structural."],
            recommended_investigation=[f"Explain why {r.label.lower()} diverges from peers using segment data."],
            consolidation=c.fin.consolidation,
        ))
    return out, meta
