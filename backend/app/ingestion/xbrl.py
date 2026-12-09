"""XBRL instance importer for Indian (Ind AS / SEBI results) filings.

Facts are mapped by element local-name. The mapping below follows Ind AS taxonomy element names used in
SEBI-format financial-results XBRL. IMPORTANT: validate it against real NSE/BSE filings before relying on it —
taxonomy versions differ, and unmapped elements are reported back rather than guessed.

Only contexts without dimensional segments are used (company-level totals). Duration facts use the context whose
end date equals the reporting period end with the longest duration; instant facts use the period-end instant.
Monetary facts in INR are converted to INR crore.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from lxml import etree

ELEMENT_MAP = {
    "RevenueFromOperations": "revenue", "OtherIncome": "other_income",
    "CostOfMaterialsConsumed": "cost_of_materials", "PurchasesOfStockInTrade": "purchases_stock_in_trade",
    "ChangesInInventoriesOfFinishedGoodsWorkInProgressAndStockInTrade": "change_in_inventories",
    "EmployeeBenefitExpense": "employee_expense", "FinanceCosts": "finance_cost",
    "DepreciationDepletionAndAmortisationExpense": "depreciation", "OtherExpenses": "other_expenses",
    "ExceptionalItemsBeforeTax": "exceptional_items", "ProfitBeforeTax": "profit_before_tax",
    "TaxExpense": "tax_expense", "ProfitLossForPeriod": "net_profit",
    "BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations": "eps_basic",
    "BasicEarningsLossPerShareFromContinuingOperations": "eps_basic",
    "Assets": "total_assets", "CurrentAssets": "current_assets", "CashAndCashEquivalents": "cash_and_equivalents",
    "CurrentInvestments": "current_investments", "TradeReceivablesCurrent": "trade_receivables",
    "Inventories": "inventory", "CurrentLiabilities": "current_liabilities",
    "TradePayablesCurrent": "trade_payables", "BorrowingsCurrent": "short_term_borrowings",
    "BorrowingsNoncurrent": "long_term_borrowings", "EquityAttributableToOwnersOfParent": "total_equity",
    "NonControllingInterest": "non_controlling_interest", "Liabilities": "total_liabilities",
    "PropertyPlantAndEquipment": "ppe_net",
    "CashFlowsFromUsedInOperatingActivities": "operating_cash_flow",
    "CashFlowsFromUsedInInvestingActivities": "investing_cash_flow",
    "CashFlowsFromUsedInFinancingActivities": "financing_cash_flow",
    "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": "capital_expenditure",
}
META = {"Symbol": "symbol", "ScripCode": "bse_code", "NameOfTheCompany": "company_name",
        "NatureOfReportStandaloneConsolidated": "consolidation", "DateOfEndOfReportingPeriod": "period_end",
        "DateOfStartOfReportingPeriod": "period_start"}
POSITIVE_OUTFLOWS = {"capital_expenditure"}  # stored as positive amounts (see metrics.py)


def _local(tag: str) -> str:
    return tag.split("}", 1)[-1]


def parse_xbrl(data: bytes) -> dict:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    root = etree.fromstring(data, parser=parser)
    contexts: dict[str, dict] = {}
    for ctx in root.iter():
        if not isinstance(ctx.tag, str) or _local(ctx.tag) != "context":
            continue
        cid = ctx.get("id")
        has_segment = any(_local(e.tag) in ("segment", "scenario") for e in ctx.iter() if isinstance(e.tag, str))
        period = {}
        for e in ctx.iter():
            if isinstance(e.tag, str) and _local(e.tag) in ("instant", "startDate", "endDate"):
                period[_local(e.tag)] = date.fromisoformat(e.text.strip()[:10])
        contexts[cid] = {"segment": has_segment, **period}
    units = {}
    for u in root.iter():
        if isinstance(u.tag, str) and _local(u.tag) == "unit":
            measures = [m.text.strip() for m in u.iter() if isinstance(m.tag, str) and _local(m.tag) == "measure"]
            units[u.get("id")] = "/".join(measures)

    meta: dict = {}
    facts: dict[str, list] = defaultdict(list)
    unmapped: set[str] = set()
    for el in root:
        if not isinstance(el.tag, str):
            continue
        name = _local(el.tag)
        if name in ("context", "unit", "schemaRef"):
            continue
        text = (el.text or "").strip()
        if name in META:
            meta[META[name]] = text
            continue
        cref = el.get("contextRef")
        if cref is None:
            continue
        if name not in ELEMENT_MAP:
            unmapped.add(name)
            continue
        ctx = contexts.get(cref, {})
        if ctx.get("segment") or el.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true":
            continue
        try:
            val = float(text)
        except ValueError:
            continue
        facts[ELEMENT_MAP[name]].append({"value": val, "unit": units.get(el.get("unitRef"), ""), **ctx})

    period_end = date.fromisoformat(meta["period_end"]) if meta.get("period_end") else max(
        c.get("endDate") or c.get("instant") for c in contexts.values() if c.get("endDate") or c.get("instant"))
    metrics: dict[str, float] = {}
    for code, cands in facts.items():
        chosen = None
        dur = [c for c in cands if c.get("endDate") == period_end and c.get("startDate")]
        if dur:
            chosen = max(dur, key=lambda c: (c["endDate"] - c["startDate"]).days)
        else:
            inst = [c for c in cands if c.get("instant") == period_end]
            chosen = inst[0] if inst else None
        if chosen is None:
            continue
        v = chosen["value"]
        unit = chosen["unit"].lower()
        if code not in ("eps_basic",) and unit.endswith("inr"):
            v = v / 1e7
        if code in POSITIVE_OUTFLOWS:
            v = abs(v)
        metrics[code] = round(v, 4)
    durations = [(c["endDate"] - c["startDate"]).days for f in facts.values() for c in f
                 if c.get("startDate") and c.get("endDate") == period_end]
    period_type = "annual" if durations and max(durations) > 300 else "quarterly"
    cons = (meta.get("consolidation") or "consolidated").strip().lower()
    return {"meta": meta, "period_end": period_end.isoformat(), "period_type": period_type,
            "fiscal_year": period_end.year + (1 if period_end.month > 3 else 0),
            "consolidation": "standalone" if cons.startswith("stand") else "consolidated",
            "metrics": metrics, "unmapped_elements": sorted(unmapped)}


def to_rows(parsed: dict, symbol_override: str | None = None, source_reference: str | None = None) -> list[dict]:
    symbol = symbol_override or parsed["meta"].get("symbol") or parsed["meta"].get("bse_code")
    return [{"symbol": symbol, "company_name": parsed["meta"].get("company_name"),
             "fiscal_year": parsed["fiscal_year"], "period_end": parsed["period_end"],
             "consolidation": parsed["consolidation"], "unit": "INR crore", "metric_code": code, "value": v,
             "period_type": parsed["period_type"], "source_reference": source_reference or "XBRL filing"}
            for code, v in parsed["metrics"].items()]
