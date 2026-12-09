"""Rule-based forensic detectors. Each rule is evaluated per fiscal year on deterministic CalcResults."""
from __future__ import annotations

from collections.abc import Callable

from app.anomaly_detection.findings import (
    Finding,
    collect_sources,
    escalate,
    evidence_item,
    max_severity,
    series_dict,
)
from app.anomaly_detection.thresholds import t
from app.financial_engine.calculator import CalcResult, Calculator

RuleFn = Callable[[Calculator, int], Finding | None]
RULES: dict[str, RuleFn] = {}


def rule(code: str):
    def deco(fn: RuleFn) -> RuleFn:
        RULES[code] = fn
        return fn
    return deco


def _r(c: Calculator, code: str, fy: int) -> CalcResult:
    return c.compute(code, fy)


def _v(c: Calculator, code: str, fy: int) -> float | None:
    r = c.compute(code, fy)
    return r.value if r.usable else None


def _m(c: Calculator, metric: str, fy: int) -> float | None:
    return c.fin.value(metric, fy)


def _finding(c: Calculator, fy: int, *, code: str, title: str, severity: str, metric: str, value: float | None,
             unit: str, methodology: str, results: list[CalcResult], history_codes: list[str],
             explanations: list[str], investigate: list[str], extra_history: dict | None = None) -> Finding:
    hist = {h: series_dict(c, h, upto=fy) for h in history_codes}
    if extra_history:
        hist.update(extra_history)
    return Finding(
        rule_code=code, category="financial", title=title, severity=severity, metric=metric,
        current_value=None if value is None else round(value, 4), unit=unit, methodology=methodology,
        fiscal_year=fy, period_end=c.fin.period_end(fy), historical_comparison=hist,
        evidence=[evidence_item(r) for r in results], source_reference=collect_sources(c, results),
        potential_explanations=explanations, recommended_investigation=investigate,
        consolidation=c.fin.consolidation,
    )


# ---------------------------------------------------------------------------------------------- 1
def _profit_ocf_trigger(c: Calculator, fy: int) -> bool:
    np0, np1 = _m(c, "net_profit", fy - 1), _m(c, "net_profit", fy)
    o0, o1 = _m(c, "operating_cash_flow", fy - 1), _m(c, "operating_cash_flow", fy)
    if None in (np0, np1, o0, o1) or np0 <= 0:
        return False
    np_growth = (np1 / np0 - 1) * 100
    ocf_declined = (o1 / o0 - 1) * 100 < t("ocf_down_min_decline_pct") if o0 > 0 else o1 < o0
    # If OCF still exceeds profit, the profit is fully cash-backed; the divergence is not a concern.
    cash_backed = np1 > 0 and o1 / np1 >= t("ocf_np_cash_backed")
    return np_growth > t("profit_up_min_growth_pct") and ocf_declined and not cash_backed


@rule("profit_up_ocf_down")
def profit_up_ocf_down(c: Calculator, fy: int) -> Finding | None:
    if not _profit_ocf_trigger(c, fy):
        return None
    ocf, npr = _m(c, "operating_cash_flow", fy), _m(c, "net_profit", fy)
    conv = _r(c, "ocf_to_net_profit", fy)
    sev = "low"  # single-year divergences are common (working-capital timing); escalate on weak/persistent
    if ocf < 0 or (conv.usable and conv.value < t("ocf_np_high_concern")):
        sev = escalate(sev)
    if _profit_ocf_trigger(c, fy - 1):
        sev = escalate(sev)
    return _finding(
        c, fy, code="profit_up_ocf_down", title="Profit rose while operating cash flow fell", severity=sev,
        metric="ocf_to_net_profit", value=conv.value if conv.usable else None, unit="x",
        methodology=(f"Net profit grew >{t('profit_up_min_growth_pct'):.0f}% YoY while operating cash flow fell "
                     f">{abs(t('ocf_down_min_decline_pct')):.0f}% and OCF/NP < {t('ocf_np_cash_backed')}. Base severity is low; it "
                     f"escalates when OCF/NP < "
                     f"{t('ocf_np_high_concern')} or OCF is negative, and again if the pattern persisted from the "
                     "prior year."),
        results=[_r(c, "net_profit_growth", fy), _r(c, "ocf_growth", fy), conv, _r(c, "accruals_ratio", fy)],
        history_codes=["ocf_to_net_profit", "net_profit_growth", "ocf_growth"],
        extra_history={"net_profit": {f"FY{y}": _m(c, "net_profit", y) for y in c.fin.years if y <= fy},
                       "operating_cash_flow": {f"FY{y}": _m(c, "operating_cash_flow", y)
                                               for y in c.fin.years if y <= fy},
                       "net_profit_value_now": npr},
        explanations=["Working-capital build-up from rapid growth (receivables/inventory) in a genuine expansion.",
                      "Timing of large customer collections or supplier payments around year end.",
                      "Aggressive revenue recognition or capitalisation of costs inflating accrual profit."],
        investigate=["Reconcile the change in receivables, inventory and payables in the cash flow statement.",
                     "Read the revenue-recognition policy and any changes to it in the annual report.",
                     "Check whether other income or non-cash gains contributed to profit growth."],
    )


@rule("low_cumulative_cash_conversion")
def low_cumulative_cash_conversion(c: Calculator, fy: int) -> Finding | None:
    yrs = [fy - 2, fy - 1, fy]
    nps = [_m(c, "net_profit", y) for y in yrs]
    ocfs = [_m(c, "operating_cash_flow", y) for y in yrs]
    if None in nps or None in ocfs or sum(nps) <= 0:
        return None
    ratio = sum(ocfs) / sum(nps)
    if ratio >= t("cum_cash_conversion_3y"):
        return None
    sev = "high" if ratio < t("cum_cash_conversion_3y") / 2 else "moderate"
    results = [_r(c, "ocf_to_net_profit", y) for y in yrs]
    f = _finding(
        c, fy, code="low_cumulative_cash_conversion", title="Weak 3-year cash conversion of profits",
        severity=sev, metric="cumulative_ocf_to_net_profit_3y", value=ratio, unit="x",
        methodology=(f"Σ OCF (FY{yrs[0]}–FY{fy}) ÷ Σ Net profit = {ratio:.2f}; below the "
                     f"{t('cum_cash_conversion_3y')} threshold."),
        results=results, history_codes=["ocf_to_net_profit"],
        explanations=["Sustained growth requiring structural working-capital investment.",
                      "Profits recognised ahead of cash (long credit periods, unbilled revenue).",
                      "Non-cash income (fair-value gains, share of associates) included in profit."],
        investigate=["Trend of trade receivables days and unbilled revenue over the same three years.",
                     "Notes on revenue recognition and contract assets.",
                     "Breakdown of other income and non-cash adjustments in the cash flow statement."],
    )
    f.evidence.insert(0, {"code": "cumulative_ocf_to_net_profit_3y", "label": "3-year cumulative OCF / NP",
                          "fiscal_year": fy, "value": round(ratio, 4), "unit": "x",
                          "formula": "Σ OCF ÷ Σ Net profit over 3 years", "status": "valid", "note": None})
    return f


# ---------------------------------------------------------------------------------------------- 2
def _index(c: Calculator, metric: str, fy: int) -> float | None:
    a1, r1 = _m(c, metric, fy), _m(c, "revenue", fy)
    a0, r0 = _m(c, metric, fy - 1), _m(c, "revenue", fy - 1)
    if None in (a1, r1, a0, r0) or r0 <= 0 or r1 <= 0 or a0 <= 0:
        return None
    return (a1 / r1) / (a0 / r0)


def _receivables_trigger(c: Calculator, fy: int) -> bool:
    dsri = _index(c, "trade_receivables", fy)
    rg, recg = _v(c, "revenue_growth", fy), _v(c, "receivables_growth", fy)
    rec, rev = _m(c, "trade_receivables", fy), _m(c, "revenue", fy)
    if dsri is None or rg is None or recg is None or rec / rev < 0.03:  # materiality: < ~11 days of sales
        return False
    days_up = (rec / rev - _m(c, "trade_receivables", fy - 1) / _m(c, "revenue", fy - 1)) * 365
    return dsri > t("dsri_moderate") and (recg - rg) > t("receivables_spread_pp") and days_up >= t("min_days_increase")


@rule("receivables_outpacing_revenue")
def receivables_outpacing_revenue(c: Calculator, fy: int) -> Finding | None:
    if not _receivables_trigger(c, fy):
        return None
    dsri = _index(c, "trade_receivables", fy)
    sev = "high" if dsri > t("dsri_high") else "moderate"
    if _receivables_trigger(c, fy - 1):
        sev = escalate(sev)
    f = _finding(
        c, fy, code="receivables_outpacing_revenue", title="Receivables growing much faster than revenue",
        severity=sev, metric="dsri", value=dsri, unit="index",
        methodology=(f"Days-Sales-in-Receivables Index = (Rec_t/Rev_t) ÷ (Rec_t−1/Rev_t−1) = {dsri:.2f} "
                     f"(> {t('dsri_moderate')}; Beneish manipulator mean {t('dsri_high')}), with receivables growth "
                     f"exceeding revenue growth by > {t('receivables_spread_pp'):.0f} pp and days outstanding up "
                     f">= {t('min_days_increase'):.0f} days. Escalated if repeated."),
        results=[_r(c, "receivables_growth", fy), _r(c, "revenue_growth", fy), _r(c, "dso", fy),
                 _r(c, "dso", fy - 1)],
        history_codes=["dso", "receivables_growth", "revenue_growth"],
        explanations=["Deliberate extension of credit terms to win business or support distributors.",
                      "Concentration in a slow-paying customer segment (e.g. government, export).",
                      "Revenue recognised before it is realisable (channel stuffing, bill-and-hold)."],
        investigate=["Ageing schedule of receivables and the expected credit loss provision.",
                     "Top-customer concentration and any related-party receivables.",
                     "Quarter-end revenue spikes relative to subsequent-quarter collections."],
    )
    f.evidence.insert(0, {"code": "dsri", "label": "Days-Sales-in-Receivables Index", "fiscal_year": fy,
                          "value": round(dsri, 4), "unit": "index",
                          "formula": "(Receivables_t ÷ Revenue_t) ÷ (Receivables_t−1 ÷ Revenue_t−1)",
                          "status": "valid", "note": None})
    return f


# ---------------------------------------------------------------------------------------------- 3
def _inventory_trigger(c: Calculator, fy: int) -> bool:
    idx = _index(c, "inventory", fy)
    inv, rev = _m(c, "inventory", fy), _m(c, "revenue", fy)
    ig, rg = _v(c, "inventory_growth", fy), _v(c, "revenue_growth", fy)
    if idx is None or ig is None or rg is None or inv / rev < 0.03:
        return False
    days_up = (inv / rev - _m(c, "inventory", fy - 1) / _m(c, "revenue", fy - 1)) * 365
    return idx > t("inventory_index_moderate") and (ig - rg) > t("receivables_spread_pp") and days_up >= t("min_days_increase")


@rule("inventory_outpacing_sales")
def inventory_outpacing_sales(c: Calculator, fy: int) -> Finding | None:
    if not _inventory_trigger(c, fy):
        return None
    idx = _index(c, "inventory", fy)
    sev = "high" if idx > t("inventory_index_high") else "moderate"
    if _inventory_trigger(c, fy - 1):
        sev = escalate(sev)
    f = _finding(
        c, fy, code="inventory_outpacing_sales", title="Inventory accumulating faster than sales", severity=sev,
        metric="inventory_index", value=idx, unit="index",
        methodology=(f"Inventory index = (Inv_t/Rev_t) ÷ (Inv_t−1/Rev_t−1) = {idx:.2f} (> "
                     f"{t('inventory_index_moderate')}), with inventory growth exceeding revenue growth by > "
                     f"{t('receivables_spread_pp'):.0f} pp."),
        results=[_r(c, "inventory_growth", fy), _r(c, "revenue_growth", fy), _r(c, "dio", fy),
                 _r(c, "dio", fy - 1)],
        history_codes=["dio", "inventory_turnover", "inventory_growth"],
        explanations=["Planned stock build ahead of a launch, price increase or supply disruption.",
                      "Slowing demand leaving unsold finished goods.",
                      "Obsolete or overvalued inventory not yet written down."],
        investigate=["Split of inventory into raw materials, WIP and finished goods.",
                     "Inventory write-downs and provisioning policy.",
                     "Management commentary on demand and order book."],
    )
    f.evidence.insert(0, {"code": "inventory_index", "label": "Inventory index", "fiscal_year": fy,
                          "value": round(idx, 4), "unit": "index",
                          "formula": "(Inventory_t ÷ Revenue_t) ÷ (Inventory_t−1 ÷ Revenue_t−1)",
                          "status": "valid", "note": None})
    return f


# ---------------------------------------------------------------------------------------------- 4
@rule("rapid_debt_accumulation")
def rapid_debt_accumulation(c: Calculator, fy: int) -> Finding | None:
    dg, rg = _v(c, "debt_growth", fy), _v(c, "revenue_growth", fy)
    nde, de = _v(c, "net_debt_to_ebitda", fy), _v(c, "debt_to_equity", fy)
    debt, ta = _v(c, "total_debt", fy), _m(c, "total_assets", fy)
    material = debt is not None and ta and debt / ta >= 0.05
    growth_trigger = bool(material and dg is not None and rg is not None and dg > t("debt_growth_pct")
                          and dg > 2 * max(rg, 0))
    leverage_trigger = (nde is not None and nde > t("net_debt_ebitda_high")) or (
        de is not None and de > t("debt_to_equity_high"))
    if not (growth_trigger or leverage_trigger):
        return None
    sev = "moderate"
    if leverage_trigger:
        sev = "high"
    if growth_trigger and nde is not None and nde > t("net_debt_ebitda_critical"):
        sev = "critical"
    return _finding(
        c, fy, code="rapid_debt_accumulation",
        title="Rapid debt accumulation" if growth_trigger else "Elevated leverage", severity=sev,
        metric="debt_growth" if growth_trigger else "net_debt_to_ebitda",
        value=dg if growth_trigger else nde, unit="%" if growth_trigger else "x",
        methodology=(f"Triggers when total debt grows > {t('debt_growth_pct'):.0f}% and more than twice revenue "
                     f"growth (debt ≥5% of assets), or when net debt/EBITDA > {t('net_debt_ebitda_high')}x or D/E > "
                     f"{t('debt_to_equity_high')}x. Critical when debt growth coincides with net debt/EBITDA > "
                     f"{t('net_debt_ebitda_critical')}x."),
        results=[_r(c, "debt_growth", fy), _r(c, "revenue_growth", fy), _r(c, "net_debt_to_ebitda", fy),
                 _r(c, "debt_to_equity", fy), _r(c, "total_debt", fy)],
        history_codes=["total_debt", "debt_to_equity", "net_debt_to_ebitda"],
        explanations=["Debt-funded capacity expansion or acquisition with returns still to come.",
                      "Accounting change: Ind AS 116 (from FY2020) brought lease liabilities onto the balance sheet, "
                      "and some data sources include them in borrowings.",
                      "Consolidation of a newly formed or acquired lending/financing subsidiary.",
                      "Working-capital stress being funded by short-term borrowing.",
                      "Funding of related parties or group companies."],
        investigate=["Use of borrowed funds (capex schedule, acquisitions, loans to related parties).",
                     "Maturity profile and covenant disclosures; credit rating actions.",
                     "Short-term vs long-term borrowing mix and refinancing risk."],
    )


# ---------------------------------------------------------------------------------------------- 5
@rule("declining_interest_coverage")
def declining_interest_coverage(c: Calculator, fy: int) -> Finding | None:
    i2, i1, i0 = _v(c, "interest_coverage", fy), _v(c, "interest_coverage", fy - 1), _v(c, "interest_coverage", fy - 2)
    if i2 is None:
        return None
    declining = i1 is not None and i0 is not None and i2 < i1 < i0
    if i2 < t("icr_critical"):
        sev = "critical"
    elif i2 < t("icr_high") and (declining or (i1 is not None and i2 < i1)):
        sev = "high"
    elif declining and i2 < t("icr_moderate"):
        sev = "moderate"
    else:
        return None
    return _finding(
        c, fy, code="declining_interest_coverage", title="Interest coverage deteriorating", severity=sev,
        metric="interest_coverage", value=i2, unit="x",
        methodology=(f"EBIT ÷ finance costs. Moderate when it declined two consecutive years to below "
                     f"{t('icr_moderate')}x; high below {t('icr_high')}x while falling; critical below "
                     f"{t('icr_critical')}x (EBIT does not cover interest)."),
        results=[_r(c, "interest_coverage", y) for y in (fy - 2, fy - 1, fy)] + [_r(c, "ebit", fy)],
        history_codes=["interest_coverage", "ebit"],
        extra_history={"finance_cost": {f"FY{y}": _m(c, "finance_cost", y) for y in c.fin.years if y <= fy}},
        explanations=["Rising interest rates or higher borrowing to fund expansion.",
                      "Cyclical earnings downturn temporarily compressing EBIT.",
                      "Structural decline in profitability against a fixed debt load."],
        investigate=["Debt servicing schedule and any restructuring or moratorium disclosures.",
                     "Capitalised interest (which flatters the reported finance cost).",
                     "Credit rating rationale documents."],
    )


# ---------------------------------------------------------------------------------------------- 6
@rule("deteriorating_operating_margin")
def deteriorating_operating_margin(c: Calculator, fy: int) -> Finding | None:
    m = {y: _v(c, "ebitda_margin", y) for y in (fy - 3, fy - 2, fy - 1, fy)}
    if m[fy] is None or m[fy - 1] is None:
        return None
    yoy_bps = (m[fy] - m[fy - 1]) * 100
    sev = None
    if yoy_bps <= -t("margin_drop_bps"):
        sev = "moderate" if yoy_bps <= -2 * t("margin_drop_bps") else "low"
    # consecutive declines over the last two or three years, cumulatively large
    for span in (3, 2):
        pts = [m[fy - k] for k in range(span, -1, -1)]
        if None in pts or not all(b < a for a, b in zip(pts, pts[1:])):
            continue
        cum = (pts[-1] - pts[0]) * 100
        if cum <= -t("margin_cum_drop_bps"):
            sev = max_severity(sev or "moderate", "moderate" if cum > -2 * t("margin_cum_drop_bps") else "high")
            break
    if sev is None:
        return None
    return _finding(
        c, fy, code="deteriorating_operating_margin", title="Operating (EBITDA) margin deteriorating",
        severity=sev, metric="ebitda_margin", value=m[fy], unit="%",
        methodology=(f"EBITDA margin change of {yoy_bps:,.0f} bps YoY (threshold −{t('margin_drop_bps'):.0f} bps) "
                     f"or consecutive declines over the last 2–3 years totalling ≥{t('margin_cum_drop_bps'):.0f} bps."),
        results=[_r(c, "ebitda_margin", fy), _r(c, "ebitda_margin", fy - 1), _r(c, "gross_margin", fy)],
        history_codes=["ebitda_margin", "gross_margin"],
        explanations=["Input-cost inflation not yet passed through to customers.",
                      "Competitive pricing pressure or adverse product mix.",
                      "Operating deleverage from falling volumes."],
        investigate=["Raw-material and employee-cost trends as a share of revenue.",
                     "Segment-wise margin disclosure.",
                     "Management commentary on pricing and cost actions."],
    )


# ---------------------------------------------------------------------------------------------- 7
def _material_exceptional(c: Calculator, y: int) -> bool:
    e, p = _m(c, "exceptional_items", y), _m(c, "profit_before_tax", y)
    if e is None or e == 0:
        return False
    return p is None or p == 0 or abs(e) / abs(p) >= 0.02


@rule("frequent_exceptional_items")
def frequent_exceptional_items(c: Calculator, fy: int) -> Finding | None:
    if not _material_exceptional(c, fy):
        return None
    window = [y for y in range(fy - 4, fy + 1) if y in c.fin.periods]
    count = sum(_material_exceptional(c, y) for y in window)
    share = _v(c, "exceptional_to_pbt", fy)
    exc = _m(c, "exceptional_items", fy)
    sev = None
    if count >= t("exceptional_years_of_5"):
        sev = "moderate"
    if share is not None and share > t("exceptional_share_pbt_pct"):
        sev = max_severity(sev or "low", "moderate" if exc > 0 else "low")
    if sev is None:
        return None
    return _finding(
        c, fy, code="frequent_exceptional_items",
        title=f"Exceptional items reported in {count} of the last {len(window)} years", severity=sev,
        metric="exceptional_items", value=exc, unit="INR crore",
        methodology=(f"Counts years with material exceptional items (≥2% of PBT). Flags ≥"
                     f"{t('exceptional_years_of_5'):.0f} of 5 years, or a single item > "
                     f"{t('exceptional_share_pbt_pct'):.0f}% of PBT (gains weighted higher as they flatter profit)."),
        results=[_r(c, "exceptional_to_pbt", fy)],
        history_codes=["exceptional_to_pbt"],
        extra_history={"exceptional_items": {f"FY{y}": _m(c, "exceptional_items", y) for y in window}},
        explanations=["Genuine one-off events (asset sales, restructuring, litigation settlements).",
                      "Classification of recurring costs as exceptional to flatter 'core' profit."],
        investigate=["Nature of each exceptional item in the notes to accounts.",
                     "Whether similar items recur under different descriptions."],
    )


# ---------------------------------------------------------------------------------------------- 8
@rule("rising_contingent_liabilities")
def rising_contingent_liabilities(c: Calculator, fy: int) -> Finding | None:
    cl1, cl0 = _m(c, "contingent_liabilities", fy), _m(c, "contingent_liabilities", fy - 1)
    ratio = _v(c, "contingent_liabilities_to_equity", fy)
    if cl1 is None or ratio is None:
        return None
    growth = (cl1 / cl0 - 1) * 100 if cl0 and cl0 > 0 else None
    grew = growth is not None and growth > t("contingent_growth_pct")
    if ratio > t("contingent_to_equity_high_pct"):
        sev = "high" if not grew else "critical"
    elif grew and ratio > t("contingent_to_equity_moderate_pct"):
        sev = "moderate"
    else:
        return None
    return _finding(
        c, fy, code="rising_contingent_liabilities", title="Contingent liabilities rising relative to net worth",
        severity=sev, metric="contingent_liabilities_to_equity", value=ratio, unit="%",
        methodology=(f"Contingent liabilities growth > {t('contingent_growth_pct'):.0f}% with CL/equity > "
                     f"{t('contingent_to_equity_moderate_pct'):.0f}%, or CL/equity > "
                     f"{t('contingent_to_equity_high_pct'):.0f}%."),
        results=[_r(c, "contingent_liabilities_to_equity", fy), _r(c, "contingent_liabilities_to_equity", fy - 1)],
        history_codes=["contingent_liabilities_to_equity"],
        extra_history={"contingent_liabilities": {f"FY{y}": _m(c, "contingent_liabilities", y)
                                                  for y in c.fin.years if y <= fy},
                       "growth_pct": None if growth is None else round(growth, 2)},
        explanations=["Tax demands under appeal, which are common and often resolved in the company's favour.",
                      "Guarantees given on behalf of subsidiaries or related parties.",
                      "Material litigation whose outcome could crystallise into a liability."],
        investigate=["Break-up of contingent liabilities (tax, guarantees, claims) in the notes.",
                     "Guarantees provided for related parties and their financial health.",
                     "Auditor's emphasis of matter or key audit matters on litigation."],
    )


# ---------------------------------------------------------------------------------------------- 9
@rule("unusual_related_party_transactions")
def unusual_related_party_transactions(c: Calculator, fy: int) -> Finding | None:
    ratio = _v(c, "rpt_to_revenue", fy)
    r1, r0 = _m(c, "related_party_transactions", fy), _m(c, "related_party_transactions", fy - 1)
    rg = _v(c, "revenue_growth", fy)
    if ratio is None:
        return None
    growth = (r1 / r0 - 1) * 100 if r0 and r0 > 0 else None
    level = ratio > t("rpt_to_revenue_pct")
    jump = growth is not None and growth > t("rpt_growth_pct") and (rg is None or rg < 20)
    if not (level or jump):
        return None
    sev = "high" if (level and jump) else "moderate"
    return _finding(
        c, fy, code="unusual_related_party_transactions", title="Unusual related-party transaction activity",
        severity=sev, metric="rpt_to_revenue", value=ratio, unit="%",
        methodology=(f"RPT/revenue > {t('rpt_to_revenue_pct'):.0f}% (SEBI LODR Reg. 23 materiality reference) or "
                     f"RPT value up > {t('rpt_growth_pct'):.0f}% while revenue grew < 20%."),
        results=[_r(c, "rpt_to_revenue", fy), _r(c, "revenue_growth", fy)],
        history_codes=["rpt_to_revenue"],
        extra_history={"related_party_transactions": {f"FY{y}": _m(c, "related_party_transactions", y)
                                                      for y in c.fin.years if y <= fy},
                       "rpt_growth_pct": None if growth is None else round(growth, 2)},
        explanations=["Group operating structure where a related entity is a key supplier or distributor.",
                      "Arm's-length transactions approved by shareholders under Reg. 23.",
                      "Value transfer to promoter entities via pricing or loans."],
        investigate=["RPT note: counterparties, nature, pricing basis and outstanding balances.",
                     "Shareholder/audit-committee approvals for material RPTs.",
                     "Loans, advances and guarantees to related parties."],
    )


# ---------------------------------------------------------------------------------------------- 10
@rule("profit_revenue_divergence")
def profit_revenue_divergence(c: Calculator, fy: int) -> Finding | None:
    npg, rg, eg = _v(c, "net_profit_growth", fy), _v(c, "revenue_growth", fy), _v(c, "ebitda_growth", fy)
    if None in (npg, rg, eg):
        return None
    if not (npg > t("profit_up_revenue_down_pct") and rg < 0 and eg <= 0):
        return None
    oi1, oi0 = _m(c, "other_income", fy), _m(c, "other_income", fy - 1)
    return _finding(
        c, fy, code="profit_revenue_divergence", title="Profit rising while revenue and EBITDA fall",
        severity="moderate", metric="net_profit_growth", value=npg, unit="%",
        methodology=(f"Net profit grew > {t('profit_up_revenue_down_pct'):.0f}% while revenue and EBITDA declined — "
                     "the improvement must come from items below EBITDA (other income, finance cost, tax, "
                     "exceptional items)."),
        results=[_r(c, "net_profit_growth", fy), _r(c, "revenue_growth", fy), _r(c, "ebitda_growth", fy)],
        history_codes=["net_profit_growth", "revenue_growth", "ebitda_growth"],
        extra_history={"other_income": {f"FY{fy - 1}": oi0, f"FY{fy}": oi1}},
        explanations=["Lower tax rate, deferred-tax credit or reduced interest burden after deleveraging.",
                      "One-off other income (treasury gains, asset sales).",
                      "Earnings management through non-operating items."],
        investigate=["Bridge from EBITDA to net profit for both years.",
                     "Composition of other income and effective tax rate."],
    )


@rule("effective_tax_rate_swing")
def effective_tax_rate_swing(c: Calculator, fy: int) -> Finding | None:
    def etr(y):
        p, tx = _m(c, "profit_before_tax", y), _m(c, "tax_expense", y)
        return None if p is None or tx is None or p <= 0 else tx / p * 100
    e1, e0 = etr(fy), etr(fy - 1)
    if e1 is None or e0 is None or abs(e1 - e0) <= t("tax_rate_swing_pp"):
        return None
    return _finding(
        c, fy, code="effective_tax_rate_swing", title="Large swing in effective tax rate", severity="low",
        metric="effective_tax_rate", value=e1, unit="%",
        methodology=f"Effective tax rate (tax ÷ PBT) moved {e1 - e0:+.1f} pp (threshold ±{t('tax_rate_swing_pp'):.0f} pp).",
        results=[_r(c, "net_profit_growth", fy)], history_codes=[],
        extra_history={"effective_tax_rate": {f"FY{fy - 1}": round(e0, 2), f"FY{fy}": round(e1, 2)}},
        explanations=["Transition to the new concessional corporate tax regime (Sec. 115BAA).",
                      "Deferred-tax asset recognition or reversal.", "Tax holidays expiring or starting."],
        investigate=["Tax reconciliation note in the annual report."],
    )


def run_rules(c: Calculator, years: list[int] | None = None) -> list[Finding]:
    out: list[Finding] = []
    for fy in years or c.fin.years:
        for fn in RULES.values():
            f = fn(c, fy)
            if f is not None:
                out.append(f)
    return out
