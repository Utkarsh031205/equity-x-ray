"""Hybrid red-flag engine: rules + self-history statistics + Isolation Forest + peer comparison +
statement data-quality checks. Pure functions over Calculators (no database access)."""
from __future__ import annotations

from app.anomaly_detection.findings import SEVERITY_RANK, Finding
from app.anomaly_detection.ml import FEATURES, company_year_features, isolation_forest
from app.anomaly_detection.peer import peer_findings
from app.anomaly_detection.rules import run_rules
from app.anomaly_detection.statistical import trend_findings, zscore_findings
from app.anomaly_detection.thresholds import t
from app.financial_engine.calculator import Calculator
from app.financial_engine.validation import validate_period

DETECTION_VERSION = "ad-1.0.0"


def ml_findings(calcs: dict[int, Calculator]) -> tuple[dict[int, list[Finding]], dict]:
    rows = []
    for c in calcs.values():
        rows.extend(company_year_features(c))
    results, meta = isolation_forest(rows)
    out: dict[int, list[Finding]] = {cid: [] for cid in calcs}
    for res in results:
        if not res.is_anomaly:
            continue
        c = calcs[res.company_id]
        drivers = ", ".join(f"{d['label']} {d['value']:,.2f} (robust z {d['robust_z']:+.1f})" for d in res.drivers)
        out[res.company_id].append(Finding(
            rule_code="isolation_forest", category="ml",
            title=f"Company-year FY{res.fiscal_year} is unusual across the universe (Isolation Forest)",
            severity="moderate" if res.percentile >= 98 else "low", metric="anomaly_score",
            current_value=res.score, unit="score",
            methodology=(f"Isolation Forest (300 trees, contamination {t('isolation_forest_contamination')}, seed 42) "
                         f"on {meta['rows']} company-years and {len(FEATURES)} robust-scaled forensic features. "
                         f"Anomaly percentile {res.percentile}. Main drivers: {drivers}."
                         + (f" Imputed (median) features: {', '.join(res.imputed)}." if res.imputed else "")),
            fiscal_year=res.fiscal_year, period_end=c.fin.period_end(res.fiscal_year),
            historical_comparison={"percentile": res.percentile, "drivers": res.drivers},
            evidence=[{"code": d["feature"], "label": d["label"], "fiscal_year": res.fiscal_year,
                       "value": d["value"], "unit": "", "formula": "feature", "status": "imputed" if d["imputed"]
                       else "valid", "note": f"universe median {d['universe_median']}"} for d in res.drivers],
            source_reference=[{"metric": "derived features", "fiscal_year": res.fiscal_year,
                               "source": "financial_ratios computed by EquityX-Ray"}],
            potential_explanations=["Unusual but legitimate combination of growth and investment.",
                                    "ML outliers are relative to this dataset; small universes amplify noise."],
            recommended_investigation=["Check the rule-based and statistical findings for the same year to see "
                                       "which specific relationships are unusual."],
            consolidation=c.fin.consolidation,
        ))
    return out, meta


def data_quality_findings(c: Calculator) -> list[Finding]:
    out = []
    for fy in c.fin.years:
        for issue in validate_period(c.fin, fy):
            out.append(Finding(
                rule_code=f"dq_{issue.check}", category="data_quality",
                title=f"Data consistency check failed: {issue.check.replace('_', ' ')}",
                severity="moderate" if issue.level == "error" else "informational", metric=issue.check,
                current_value=None, unit=None, methodology=issue.message, fiscal_year=fy,
                period_end=c.fin.period_end(fy), historical_comparison={}, evidence=[issue.values],
                source_reference=[{"metric": k, "fiscal_year": fy, "value": v} for k, v in issue.values.items()],
                potential_explanations=["Line-item mapping or extraction error in the imported data.",
                                        "Items present in the source but not captured by the canonical schema."],
                recommended_investigation=["Verify the figures against the published statement."],
                consolidation=c.fin.consolidation,
            ))
    return out


def detect_company(c: Calculator, *, ml: list[Finding] | None = None,
                   peers: list[Finding] | None = None) -> list[Finding]:
    findings = run_rules(c) + zscore_findings(c) + trend_findings(c) + data_quality_findings(c)
    findings += ml or []
    findings += peers or []
    findings.sort(key=lambda f: (-(f.fiscal_year or 0), -SEVERITY_RANK[f.severity], f.rule_code))
    return findings


def detect_universe(calcs: dict[int, Calculator], groups: dict[int, str], names: dict[int, str]) -> tuple[
        dict[int, list[Finding]], dict]:
    """Run detection for every company. `groups` maps company_id -> industry group name."""
    ml_by_company, ml_meta = ml_findings(calcs)
    meta = {"ml": ml_meta, "peer": {}}
    out = {}
    for cid, c in calcs.items():
        grp = groups.get(cid)
        peer_calcs = {i: pc for i, pc in calcs.items() if groups.get(i) == grp and grp is not None}
        pf, pmeta = peer_findings(cid, peer_calcs, names, grp) if grp else ([], {"skipped": "no industry group"})
        meta["peer"][cid] = pmeta
        out[cid] = detect_company(c, ml=ml_by_company.get(cid), peers=pf)
    return out, meta
