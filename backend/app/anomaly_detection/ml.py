"""Isolation Forest over company-year forensic feature vectors (whole universe).

Imputation note: missing *features* are filled with the column median for the forest only, and the
imputed feature names are reported with each finding. Reported financial data is never imputed.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import RobustScaler

from app.anomaly_detection.thresholds import t
from app.financial_engine.calculator import Calculator

FEATURES = {
    "revenue_growth": "Revenue growth (%)",
    "ocf_to_net_profit": "OCF / net profit (x)",
    "dsri": "Receivables index (DSRI)",
    "inventory_index": "Inventory index",
    "debt_growth": "Debt growth (%)",
    "ebitda_margin_change": "EBITDA margin change (pp)",
    "accruals_ratio": "Accruals ratio (%)",
    "log_interest_coverage": "log(1 + interest coverage)",
}
MIN_ROWS = 30
MAX_MISSING = 3


def _clip(v, lo, hi):
    return None if v is None else max(lo, min(hi, v))


def company_year_features(c: Calculator) -> list[dict]:
    rows = []
    for fy in c.fin.years:
        def v(code, y=fy):
            r = c.compute(code, y)
            return r.value if r.usable else None

        def idx(metric):
            a1, r1, a0, r0 = (c.fin.value(metric, fy), c.fin.value("revenue", fy),
                              c.fin.value(metric, fy - 1), c.fin.value("revenue", fy - 1))
            if None in (a1, r1, a0, r0) or min(r1, r0, a0) <= 0:
                return None
            return (a1 / r1) / (a0 / r0)

        em1, em0 = v("ebitda_margin"), v("ebitda_margin", fy - 1)
        icr = v("interest_coverage")
        feats = {
            "revenue_growth": _clip(v("revenue_growth"), -100, 300),
            "ocf_to_net_profit": _clip(v("ocf_to_net_profit"), -3, 5),
            "dsri": _clip(idx("trade_receivables"), 0, 5),
            "inventory_index": _clip(idx("inventory"), 0, 5),
            "debt_growth": _clip(v("debt_growth"), -100, 300),
            "ebitda_margin_change": None if em1 is None or em0 is None else em1 - em0,
            "accruals_ratio": _clip(v("accruals_ratio"), -50, 50),
            "log_interest_coverage": None if icr is None else math.log1p(max(0.0, min(icr, 50.0))),
        }
        if sum(x is None for x in feats.values()) <= MAX_MISSING:
            rows.append({"company_id": c.fin.company_id, "fiscal_year": fy, "features": feats})
    return rows


@dataclass
class MLResult:
    company_id: int | None
    fiscal_year: int
    score: float               # higher = more anomalous (negated sklearn score_samples)
    percentile: float          # rank of anomalousness within the universe (100 = most anomalous)
    is_anomaly: bool
    drivers: list[dict]        # top features by |robust z|
    imputed: list[str]


def isolation_forest(rows: list[dict], random_state: int = 42) -> tuple[list[MLResult], dict]:
    meta = {"rows": len(rows), "features": list(FEATURES), "min_rows": MIN_ROWS,
            "contamination": t("isolation_forest_contamination"), "random_state": random_state}
    if len(rows) < MIN_ROWS:
        meta["skipped"] = f"Need at least {MIN_ROWS} company-years; have {len(rows)}."
        return [], meta
    names = list(FEATURES)
    X = np.array([[np.nan if r["features"][n] is None else r["features"][n] for n in names] for r in rows], float)
    imputed_mask = np.isnan(X)
    med = np.nanmedian(X, axis=0)
    X = np.where(imputed_mask, med, X)
    Z = RobustScaler().fit_transform(X)
    model = IsolationForest(n_estimators=300, contamination=t("isolation_forest_contamination"),
                            random_state=random_state)
    model.fit(Z)
    pred = model.predict(Z)
    score = -model.score_samples(Z)
    order = score.argsort().argsort()
    out = []
    for i, r in enumerate(rows):
        top = np.argsort(-np.abs(Z[i]))[:3]
        drivers = [{"feature": names[j], "label": FEATURES[names[j]], "value": round(float(X[i, j]), 4),
                    "robust_z": round(float(Z[i, j]), 2), "universe_median": round(float(med[j]), 4),
                    "imputed": bool(imputed_mask[i, j])} for j in top]
        out.append(MLResult(r["company_id"], r["fiscal_year"], round(float(score[i]), 5),
                            round(100.0 * (order[i] + 1) / len(rows), 1), bool(pred[i] == -1), drivers,
                            [names[j] for j in range(len(names)) if imputed_mask[i, j]]))
    return out, meta
