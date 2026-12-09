"""Every detection threshold, with the rationale for its value.

Where a threshold comes from published research or regulation it is cited; otherwise it is labelled a
heuristic and is deliberately easy to tune. These numbers decide *when to look closer*, not guilt.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Threshold:
    value: float
    rationale: str
    kind: str = "heuristic"  # heuristic | literature | regulatory | statistical


T: dict[str, Threshold] = {
    # 1. Profit vs operating cash flow
    "profit_up_min_growth_pct": Threshold(
        5.0, "Ignore profit changes within ±5% so flat years do not trigger on rounding/noise."),
    "ocf_down_min_decline_pct": Threshold(
        -5.0, "OCF must fall by more than 5% to count as a decline, symmetric with the profit band."),
    "ocf_np_cash_backed": Threshold(
        1.0, "If OCF still exceeds net profit, the profit is fully cash-backed and a fall in OCF alone is not "
             "flagged (single-year OCF dips from working-capital timing are common)."),
    "ocf_np_high_concern": Threshold(
        0.5, "OCF below half of reported profit in the same year means most profit is in accruals."),
    "cum_cash_conversion_3y": Threshold(
        0.6, "A 3-year window smooths working-capital timing; sustained conversion below 60% means ~40% of "
             "cumulative reported profit did not become operating cash."),
    # 2. Receivables vs revenue
    "dsri_moderate": Threshold(
        1.20, "Days-Sales-in-Receivables Index above 1.2 = receivables/sales up 20% in one year.", "heuristic"),
    "dsri_high": Threshold(
        1.465, "Beneish (1999): mean DSRI of earnings manipulators was 1.465 vs 1.031 for non-manipulators.",
        "literature"),
    "min_days_increase": Threshold(
        5.0, "Receivable/inventory days must also rise by >=5 days: at low day counts (e.g. 8 -> 11 days) index "
             "ratios swing on rounding alone, especially when days are reported as whole numbers."),
    "receivables_spread_pp": Threshold(
        15.0, "Receivables growth exceeding revenue growth by >15 percentage points."),
    # 3. Inventory vs sales
    "inventory_index_moderate": Threshold(
        1.20, "Inventory/revenue up 20% in one year (inventory analogue of DSRI)."),
    "inventory_index_high": Threshold(
        1.40, "Inventory/revenue up 40% in one year; no canonical published cut-off — tunable heuristic."),
    # 4. Debt accumulation
    "debt_growth_pct": Threshold(
        30.0, "Total debt up >30% in a year while revenue grows at less than half that pace."),
    "net_debt_ebitda_high": Threshold(
        3.5, "Net debt/EBITDA above ~3–4x is widely treated by credit analysts as stretched for "
             "industrial companies."),
    "net_debt_ebitda_critical": Threshold(
        5.0, "Above 5x, debt would take >5 years of entire EBITDA to repay."),
    "debt_to_equity_high": Threshold(2.0, "Debt twice the equity base for a non-financial company."),
    # 5. Interest coverage
    "icr_moderate": Threshold(3.0, "Coverage below 3x leaves limited buffer against an EBIT decline."),
    "icr_high": Threshold(1.5, "Below 1.5x, a modest earnings shock makes interest unserviceable from EBIT."),
    "icr_critical": Threshold(1.0, "Below 1x, operating profit does not cover finance costs."),
    # 6. Margins
    "margin_drop_bps": Threshold(300.0, "EBITDA margin down ≥300 bps in one year."),
    "margin_cum_drop_bps": Threshold(500.0, "≥500 bps cumulative decline across 2–3 consecutive annual declines."),
    # 7. Exceptional items
    "exceptional_years_of_5": Threshold(
        3.0, "Exceptional items in 3+ of the last 5 years suggests 'non-recurring' items are recurring."),
    "exceptional_share_pbt_pct": Threshold(20.0, "A single year's exceptional item exceeding 20% of PBT."),
    # 8. Contingent liabilities
    "contingent_growth_pct": Threshold(25.0, "Contingent liabilities up >25% in a year."),
    "contingent_to_equity_moderate_pct": Threshold(10.0, "Contingent liabilities above 10% of net worth."),
    "contingent_to_equity_high_pct": Threshold(50.0, "Contingent liabilities above half of net worth."),
    # 9. Related-party transactions
    "rpt_to_revenue_pct": Threshold(
        10.0, "SEBI LODR Reg. 23: an RPT is 'material' if it exceeds ₹1,000 crore or 10% of annual "
              "consolidated turnover (whichever is lower), requiring shareholder approval.", "regulatory"),
    "rpt_growth_pct": Threshold(50.0, "RPT value up >50% in a year while revenue grows <20%."),
    # 10. Inconsistent trends
    "profit_up_revenue_down_pct": Threshold(
        20.0, "Net profit up >20% while revenue and EBITDA fall — profit driven by items below EBITDA."),
    "tax_rate_swing_pp": Threshold(10.0, "Effective tax rate moves >10 percentage points year-on-year."),
    # Statistical
    "modified_z": Threshold(
        3.5, "Iglewicz & Hoaglin (1993): |modified z| > 3.5 (median/MAD based) flags potential outliers; "
             "robust to the small samples typical of annual data.", "statistical"),
    "min_history_points": Threshold(4.0, "Need ≥4 prior years before a self-history z-score is computed."),
    "trend_pvalue": Threshold(
        0.10, "Kendall's tau p-value for a monotonic adverse trend over the last 5 years. With n=5 only an "
              "almost perfectly monotone sequence passes.", "statistical"),
    "isolation_forest_contamination": Threshold(
        0.05, "Prior estimate that ~5% of company-years are unusual; the forest is a ranking aid, not a "
              "classifier.", "statistical"),
    "peer_ratio_adverse": Threshold(1.5, "Metric is ≥1.5x worse than the peer median (DSO, DIO, leverage)."),
    "peer_margin_gap_pp": Threshold(8.0, "Margin ≥8 percentage points below the peer median."),
    "min_peers": Threshold(2.0, "At least two other companies in the same industry group are required."),
}


def t(key: str) -> float:
    return T[key].value
