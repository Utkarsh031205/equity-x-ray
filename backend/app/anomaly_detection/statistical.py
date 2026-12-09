"""Self-history statistics: robust (median/MAD) z-scores and rolling monotonic-trend tests."""
from __future__ import annotations

import numpy as np
from scipy import stats

from app.anomaly_detection.findings import Finding, collect_sources, evidence_item, series_dict
from app.anomaly_detection.thresholds import t
from app.financial_engine.calculator import Calculator

# metric -> adverse direction ("high" means a high value is the concerning one)
ADVERSE_DIRECTION = {
    "ebitda_margin": "low",
    "net_profit_margin": "low",
    "ocf_to_net_profit": "low",
    "interest_coverage": "low",
    "dso": "high",
    "dio": "high",
    "debt_to_equity": "high",
    "accruals_ratio": "high",
}


def modified_z(history: list[float], x: float) -> float | None:
    """Iglewicz–Hoaglin modified z-score of x against history. Falls back to mean absolute deviation
    (scaled by 1.253314) when MAD is zero; returns None if the history has no dispersion at all."""
    arr = np.asarray(history, dtype=float)
    med = float(np.median(arr))
    mad = float(np.median(np.abs(arr - med)))
    if mad > 0:
        return 0.6745 * (x - med) / mad
    mean_ad = float(np.mean(np.abs(arr - med)))
    if mean_ad == 0:
        return None
    return (x - med) / (1.253314 * mean_ad)


def zscore_findings(c: Calculator, years: list[int] | None = None) -> list[Finding]:
    out = []
    years = years or c.fin.years
    for code, direction in ADVERSE_DIRECTION.items():
        series = c.series_values(code)
        for fy in years:
            x = series.get(fy)
            hist = [v for y, v in series.items() if y < fy and v is not None]
            if x is None or len(hist) < t("min_history_points"):
                continue
            z = modified_z(hist, x)
            if z is None or abs(z) <= t("modified_z"):
                continue
            if (direction == "high" and z < 0) or (direction == "low" and z > 0):
                continue  # unusual but in the favourable direction
            r = c.compute(code, fy)
            out.append(Finding(
                rule_code=f"zscore_{code}", category="statistical",
                title=f"{r.label} is a statistical outlier versus the company's own history",
                severity="moderate" if abs(z) > 5 else "low", metric=code, current_value=round(x, 4), unit=r.unit,
                methodology=(f"Modified z-score (median/MAD) of FY{fy} value against {len(hist)} prior years = "
                             f"{z:.2f}; threshold |z| > {t('modified_z')} (Iglewicz & Hoaglin 1993). Only the "
                             "adverse direction is flagged."),
                fiscal_year=fy, period_end=c.fin.period_end(fy),
                historical_comparison={code: series_dict(c, code, upto=fy), "median_prior": round(float(np.median(hist)), 4),
                                       "modified_z": round(z, 3)},
                evidence=[evidence_item(r)], source_reference=collect_sources(c, [r]),
                potential_explanations=["A genuine structural change in the business (new segment, acquisition).",
                                        "A one-off event affecting a single year.",
                                        "A change in accounting policy or classification."],
                recommended_investigation=[f"Explain the FY{fy} change in {r.label.lower()} from the notes and "
                                           "management discussion."],
                consolidation=c.fin.consolidation,
            ))
    return out


TREND_METRICS = {"ocf_to_net_profit": "low", "ebitda_margin": "low", "interest_coverage": "low", "dso": "high"}


def trend_findings(c: Calculator, window: int = 5) -> list[Finding]:
    """Kendall-tau monotonic trend over the latest `window` years, with a Theil–Sen slope estimate."""
    out = []
    if not c.fin.years:
        return out
    fy = c.fin.years[-1]
    for code, direction in TREND_METRICS.items():
        pts = [(y, v) for y, v in c.series_values(code).items() if v is not None and y > fy - window]
        if len(pts) < window:
            continue
        ys, vs = np.array([p[0] for p in pts], float), np.array([p[1] for p in pts], float)
        tau, p = stats.kendalltau(ys, vs)
        if np.isnan(tau) or p >= t("trend_pvalue"):
            continue
        if (direction == "low" and tau > 0) or (direction == "high" and tau < 0):
            continue
        slope, intercept, lo, hi = stats.theilslopes(vs, ys)
        start, end = vs[0], vs[-1]
        rel = abs(end - start) / abs(start) if start else None
        r = c.compute(code, fy)
        out.append(Finding(
            rule_code=f"trend_{code}", category="statistical",
            title=f"Persistent adverse trend in {r.label.lower()} over {window} years",
            severity="moderate" if rel is not None and rel > 0.3 else "low", metric=code,
            current_value=round(float(end), 4), unit=r.unit,
            methodology=(f"Kendall's tau = {tau:.2f} (p = {p:.3f} < {t('trend_pvalue')}) over FY{int(ys[0])}–FY{fy}; "
                         f"Theil–Sen slope {slope:+.3f} {r.unit}/year (95% CI {lo:+.3f} to {hi:+.3f})."),
            fiscal_year=fy, period_end=c.fin.period_end(fy),
            historical_comparison={code: series_dict(c, code, upto=fy), "theil_sen_slope": round(float(slope), 4),
                                   "kendall_tau": round(float(tau), 3), "p_value": round(float(p), 4)},
            evidence=[evidence_item(c.compute(code, int(y))) for y in ys],
            source_reference=collect_sources(c, [c.compute(code, int(y)) for y in ys]),
            potential_explanations=["Gradual structural change in competitive position or cost base.",
                                    "Sustained investment phase depressing the metric temporarily."],
            recommended_investigation=["Review multi-year management commentary for an explanation of the trend."],
            consolidation=c.fin.consolidation,
        ))
    return out
