"""Accounting-identity and sanity checks run on every imported period.

Tolerances (documented rationale):
* Balance-sheet identity: 0.5% of total assets — published statements are rounded to the nearest
  crore/lakh line-by-line, so tiny residuals are expected; anything larger implies a mapping/extraction
  error or a missing line item.
* PBT reconciliation: max(1 crore, 1% of revenue) — EBIT here excludes other income, and rounding across
  ~8 lines accumulates.
* Tax reconciliation: max(0.5 crore, 0.5% of PBT) — share of associates/JVs and discontinued operations
  can legitimately create small differences; larger gaps are flagged as warnings, not failures.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from app.financial_engine.dataset import CompanyFinancials

NON_NEGATIVE = ("revenue", "total_assets", "trade_receivables", "inventory", "current_assets",
                "current_liabilities", "cash_and_equivalents", "short_term_borrowings", "long_term_borrowings",
                "capital_expenditure", "contingent_liabilities", "related_party_transactions")


@dataclass
class ValidationIssue:
    fiscal_year: int
    level: str  # warning | error
    check: str
    message: str
    values: dict

    def to_dict(self) -> dict:
        return asdict(self)


def validate_period(fin: CompanyFinancials, fy: int) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    v = lambda m: fin.value(m, fy)  # noqa: E731

    for m in NON_NEGATIVE:
        val = v(m)
        if val is not None and val < 0:
            issues.append(ValidationIssue(fy, "error", "non_negative", f"{m} is negative ({val:,.2f}).", {m: val}))

    ta, te, tl = v("total_assets"), v("total_equity"), v("total_liabilities")
    nci = v("non_controlling_interest") or 0.0
    if None not in (ta, te, tl):
        diff = ta - (te + nci + tl)
        if abs(diff) > 0.005 * abs(ta):
            issues.append(ValidationIssue(
                fy, "error", "balance_sheet_identity",
                f"Total assets differ from equity + NCI + liabilities by {diff:,.2f} crore.",
                {"total_assets": ta, "total_equity": te, "non_controlling_interest": nci, "total_liabilities": tl}))

    ca = v("current_assets")
    if ca is not None and ta is not None and ca > ta * 1.0001:
        issues.append(ValidationIssue(fy, "error", "current_assets_le_total",
                                      "Current assets exceed total assets.", {"current_assets": ca, "total_assets": ta}))

    rev, pbt = v("revenue"), v("profit_before_tax")
    parts = {k: v(k) for k in ("cost_of_materials", "employee_expense", "other_expenses", "depreciation",
                               "finance_cost", "other_income")}
    if rev is not None and pbt is not None and None not in parts.values():
        cogs = parts["cost_of_materials"] + (v("purchases_stock_in_trade") or 0) + (v("change_in_inventories") or 0)
        computed = (rev - cogs - parts["employee_expense"] - parts["other_expenses"] - parts["depreciation"]
                    - parts["finance_cost"] + parts["other_income"] + (v("exceptional_items") or 0))
        tol = max(1.0, 0.01 * abs(rev))
        if abs(computed - pbt) > tol:
            issues.append(ValidationIssue(
                fy, "warning", "pbt_reconciliation",
                f"Reported PBT {pbt:,.2f} differs from line-item reconstruction {computed:,.2f}.",
                {"reported_pbt": pbt, "reconstructed_pbt": round(computed, 2)}))

    tax, np_ = v("tax_expense"), v("net_profit")
    if None not in (pbt, tax, np_):
        diff = (pbt - tax) - np_
        if abs(diff) > max(0.5, 0.005 * abs(pbt)):
            issues.append(ValidationIssue(
                fy, "warning", "tax_reconciliation",
                f"PBT − tax differs from reported profit by {diff:,.2f} crore (associates/discontinued ops?).",
                {"profit_before_tax": pbt, "tax_expense": tax, "net_profit": np_}))
    return issues


def validation_status(issues: list[ValidationIssue]) -> str:
    if any(i.level == "error" for i in issues):
        return "failed"
    if issues:
        return "warning"
    return "valid"
