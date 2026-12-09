"""Canonical financial line items. All monetary values are INR crore unless stated.

Sign conventions (important for correctness):
* Expenses are stored as positive amounts.
* `change_in_inventories` follows the Ind AS P&L line: positive = inventory decreased (adds to cost).
* `exceptional_items` is signed: negative = exceptional loss, positive = exceptional gain.
* `capital_expenditure` is a positive outflow amount (purchase of PPE + intangibles).
* Cash-flow totals keep their reported sign (investing usually negative).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MetricDef:
    code: str
    label: str
    statement_type: str  # income | balance | cashflow | notes
    unit: str = "INR crore"
    description: str = ""


_DEFS = [
    # Income statement
    MetricDef("revenue", "Revenue from operations", "income"),
    MetricDef("other_income", "Other income", "income"),
    MetricDef("cost_of_materials", "Cost of materials consumed", "income"),
    MetricDef("purchases_stock_in_trade", "Purchases of stock-in-trade", "income"),
    MetricDef("change_in_inventories", "Changes in inventories of FG, WIP and stock-in-trade", "income",
              description="Positive = inventory decreased (adds to cost)."),
    MetricDef("employee_expense", "Employee benefits expense", "income"),
    MetricDef("other_expenses", "Other expenses", "income"),
    MetricDef("operating_expenses", "Total operating expenses (excl. finance cost & D&A)", "income",
              description="Used when a source reports only the expense total, not its components."),
    MetricDef("depreciation", "Depreciation and amortisation", "income"),
    MetricDef("finance_cost", "Finance costs", "income"),
    MetricDef("exceptional_items", "Exceptional items (signed)", "income",
              description="Negative = exceptional loss."),
    MetricDef("profit_before_tax", "Profit before tax", "income"),
    MetricDef("tax_expense", "Tax expense", "income"),
    MetricDef("net_profit", "Profit for the period", "income"),
    MetricDef("eps_basic", "Basic EPS", "income", unit="INR"),
    # Balance sheet
    MetricDef("total_assets", "Total assets", "balance"),
    MetricDef("ppe_net", "Property, plant & equipment (net)", "balance"),
    MetricDef("current_assets", "Total current assets", "balance"),
    MetricDef("cash_and_equivalents", "Cash and cash equivalents", "balance"),
    MetricDef("current_investments", "Current investments", "balance"),
    MetricDef("trade_receivables", "Trade receivables", "balance"),
    MetricDef("inventory", "Inventories", "balance"),
    MetricDef("current_liabilities", "Total current liabilities", "balance"),
    MetricDef("trade_payables", "Trade payables", "balance"),
    MetricDef("short_term_borrowings", "Short-term borrowings", "balance"),
    MetricDef("long_term_borrowings", "Long-term borrowings", "balance"),
    MetricDef("total_borrowings", "Total borrowings (when short/long-term split is not reported)", "balance"),
    MetricDef("total_equity", "Total equity (attributable to owners)", "balance"),
    MetricDef("non_controlling_interest", "Non-controlling interest", "balance"),
    MetricDef("total_liabilities", "Total liabilities", "balance"),
    # Cash flow
    MetricDef("operating_cash_flow", "Net cash from operating activities", "cashflow"),
    MetricDef("investing_cash_flow", "Net cash from investing activities", "cashflow"),
    MetricDef("financing_cash_flow", "Net cash from financing activities", "cashflow"),
    MetricDef("capital_expenditure", "Capital expenditure (PPE + intangibles)", "cashflow"),
    MetricDef("dividends_paid", "Dividends paid", "cashflow"),
    # Notes / disclosures
    MetricDef("contingent_liabilities", "Contingent liabilities not provided for", "notes"),
    MetricDef("related_party_transactions", "Aggregate related-party transactions", "notes"),
    MetricDef("shares_outstanding", "Shares outstanding", "notes", unit="crore shares"),
]

METRICS: dict[str, MetricDef] = {m.code: m for m in _DEFS}

# Components that Ind AS P&Ls legitimately omit when not applicable to the business.
# Absence is reported as an approximation (never silently treated as zero without saying so).
OPTIONAL_COST_COMPONENTS = ("purchases_stock_in_trade", "change_in_inventories")


def statement_type_of(code: str) -> str:
    try:
        return METRICS[code].statement_type
    except KeyError as e:
        raise ValueError(f"Unknown metric code: {code}") from e
