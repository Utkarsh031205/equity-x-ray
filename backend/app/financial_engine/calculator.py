"""Deterministic financial calculator.

Every result is a `CalcResult` carrying: formula, the exact inputs (with fiscal year, value, unit and
source statement), reporting period, unit and a validation status. Missing inputs are never replaced by
zero — they yield `insufficient_data`. Zero/negative denominators yield `division_by_zero` /
`not_meaningful` with an explanatory note.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date

from app.financial_engine.dataset import CompanyFinancials
from app.financial_engine.metrics import METRICS

ANALYSIS_VERSION = "fe-1.0.0"

VALID = "valid"
APPROXIMATE = "approximate"
INSUFFICIENT = "insufficient_data"
DIV_ZERO = "division_by_zero"
NOT_MEANINGFUL = "not_meaningful"
NOT_APPLICABLE = "not_applicable"


@dataclass
class CalcResult:
    code: str
    label: str
    fiscal_year: int
    period_end: date | None
    value: float | None
    unit: str
    formula: str
    inputs: dict = field(default_factory=dict)
    status: str = VALID
    note: str | None = None

    @property
    def usable(self) -> bool:
        return self.value is not None and self.status in (VALID, APPROXIMATE)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["period_end"] = self.period_end.isoformat() if self.period_end else None
        return d


class _Missing(Exception):
    def __init__(self, what: str, fy: int, status: str = INSUFFICIENT, note: str | None = None):
        self.what, self.fy, self.status = what, fy, status
        super().__init__(note or f"{what} not available for FY{fy}")


class _DivZero(Exception):
    pass


class _NotMeaningful(Exception):
    pass


@dataclass
class _Def:
    code: str
    label: str
    unit: str
    formula: str
    fn: Callable[[_Ctx], float]
    group: str
    not_applicable_for: tuple[str, ...] = ()


DEFS: dict[str, _Def] = {}

FINANCIAL_SECTOR_MODELS = ("banking", "insurance")


def define(code: str, label: str, unit: str, formula: str, group: str, not_applicable_for=()):
    def deco(fn):
        DEFS[code] = _Def(code, label, unit, formula, fn, group, tuple(not_applicable_for))
        return fn
    return deco


class _Ctx:
    def __init__(self, calc: Calculator, fy: int):
        self.calc, self.fy = calc, fy
        self.inputs: dict = {}
        self.notes: list[str] = []
        self.approx = False

    # base metric
    def m(self, metric: str, offset: int = 0) -> float:
        fy = self.fy + offset
        mv = self.calc.fin.get(metric, fy)
        if mv is None:
            raise _Missing(metric, fy)
        key = metric if offset == 0 else f"{metric}[FY{fy}]"
        self.inputs[key] = {"metric": metric, "label": METRICS[metric].label if metric in METRICS else metric,
                            "fiscal_year": fy, "value": float(mv.value), "unit": mv.unit,
                            "statement_id": mv.statement_id, "source": mv.source}
        return float(mv.value)

    def m_optional(self, metric: str, offset: int = 0) -> float:
        """Optional P&L component: absence is disclosed as an approximation, never silent."""
        try:
            return self.m(metric, offset)
        except _Missing:
            self.approx = True
            self.notes.append(f"{METRICS[metric].label} not reported for FY{self.fy + offset}; excluded.")
            return 0.0

    # derived quantity
    def d(self, code: str, offset: int = 0) -> float:
        fy = self.fy + offset
        r = self.calc.compute(code, fy)
        if r.value is None:
            raise _Missing(code, fy, status=r.status if r.status != VALID else INSUFFICIENT,
                           note=f"{r.label} FY{fy}: {r.note or r.status}")
        if r.status == APPROXIMATE:
            self.approx = True
            if r.note:
                self.notes.append(r.note)
        key = code if offset == 0 else f"{code}[FY{fy}]"
        self.inputs[key] = {"derived": code, "label": r.label, "fiscal_year": fy, "value": r.value,
                            "unit": r.unit, "formula": r.formula}
        return r.value

    def avg(self, name: str, derived: bool = False) -> float:
        get = self.d if derived else self.m
        closing = get(name)
        try:
            opening = get(name, -1)
            return (opening + closing) / 2.0
        except _Missing:
            self.approx = True
            self.notes.append(f"Opening {name} (FY{self.fy - 1}) unavailable; closing balance used instead of average.")
            return closing

    @staticmethod
    def div(num: float, den: float, what: str) -> float:
        if den == 0:
            raise _DivZero(f"{what} is zero")
        return num / den

    def growth(self, name: str, derived: bool = False) -> float:
        get = self.d if derived else self.m
        cur = get(name)
        prev = get(name, -1)
        if prev <= 0:
            raise _NotMeaningful(f"Prior-year {name} is {prev:,.2f} (≤ 0); growth rate is not meaningful.")
        return (cur / prev - 1.0) * 100.0


class Calculator:
    def __init__(self, fin: CompanyFinancials):
        self.fin = fin
        self._cache: dict[tuple[str, int], CalcResult] = {}

    def compute(self, code: str, fy: int) -> CalcResult:
        key = (code, fy)
        if key in self._cache:
            return self._cache[key]
        d = DEFS[code]
        res = CalcResult(code=code, label=d.label, fiscal_year=fy, period_end=self.fin.period_end(fy),
                         value=None, unit=d.unit, formula=d.formula)
        if self.fin.statement_model in d.not_applicable_for:
            res.status, res.note = NOT_APPLICABLE, (
                f"{d.label} is not applicable to {self.fin.statement_model} statement models.")
            self._cache[key] = res
            return res
        ctx = _Ctx(self, fy)
        try:
            val = d.fn(ctx)
            res.value = round(float(val), 6)
            res.status = APPROXIMATE if ctx.approx else VALID
        except _Missing as e:
            res.status, res.note = e.status, str(e)
        except _DivZero as e:
            res.status, res.note = DIV_ZERO, str(e)
        except _NotMeaningful as e:
            res.status, res.note = NOT_MEANINGFUL, str(e)
        res.inputs = ctx.inputs
        if ctx.notes:
            res.note = " ".join(dict.fromkeys([*( [res.note] if res.note else []), *ctx.notes]))
        self._cache[key] = res
        return res

    def compute_year(self, fy: int, groups: tuple[str, ...] | None = None) -> list[CalcResult]:
        return [self.compute(c, fy) for c, d in DEFS.items() if groups is None or d.group in groups]

    def compute_all(self, groups: tuple[str, ...] | None = None) -> list[CalcResult]:
        out: list[CalcResult] = []
        for fy in self.fin.years:
            out.extend(self.compute_year(fy, groups))
        return out

    def series(self, code: str) -> list[CalcResult]:
        return [self.compute(code, fy) for fy in self.fin.years]

    def series_values(self, code: str) -> dict[int, float | None]:
        return {r.fiscal_year: (r.value if r.usable else None) for r in self.series(code)}


_FIN = FINANCIAL_SECTOR_MODELS

# ---------------------------------------------------------------------------- derived line items
@define("cogs", "Cost of goods sold", "INR crore",
        "Cost of materials + Purchases of stock-in-trade + Change in inventories", "derived", _FIN)
def _cogs(x: _Ctx) -> float:
    return x.m("cost_of_materials") + x.m_optional("purchases_stock_in_trade") + x.m_optional("change_in_inventories")


@define("gross_profit", "Gross profit", "INR crore", "Revenue − COGS", "derived", _FIN)
def _gross_profit(x: _Ctx) -> float:
    return x.m("revenue") - x.d("cogs")


@define("ebitda", "EBITDA", "INR crore",
        "Revenue − COGS − Employee expense − Other expenses (excludes other income); "
        "Revenue − Total operating expenses when only the total is reported", "derived", _FIN)
def _ebitda(x: _Ctx) -> float:
    fin = x.calc.fin
    if fin.get("cost_of_materials", x.fy) is None and fin.get("operating_expenses", x.fy) is not None:
        return x.m("revenue") - x.m("operating_expenses")
    return x.m("revenue") - x.d("cogs") - x.m("employee_expense") - x.m("other_expenses")


@define("ebit", "EBIT (operating)", "INR crore", "EBITDA − Depreciation & amortisation", "derived", _FIN)
def _ebit(x: _Ctx) -> float:
    return x.d("ebitda") - x.m("depreciation")


@define("total_debt", "Total debt", "INR crore",
        "Short-term borrowings + Long-term borrowings (lease liabilities excluded); total borrowings when "
        "the split is not reported", "derived")
def _total_debt(x: _Ctx) -> float:
    fin = x.calc.fin
    if fin.get("short_term_borrowings", x.fy) is None and fin.get("total_borrowings", x.fy) is not None:
        return x.m("total_borrowings")
    return x.m("short_term_borrowings") + x.m("long_term_borrowings")


@define("net_debt", "Net debt", "INR crore", "Total debt − Cash & equivalents − Current investments", "derived")
def _net_debt(x: _Ctx) -> float:
    try:
        ci = x.m("current_investments")
    except _Missing:
        x.approx = True
        x.notes.append("Current investments not reported; net debt deducts cash only.")
        ci = 0.0
    return x.d("total_debt") - x.m("cash_and_equivalents") - ci


@define("free_cash_flow", "Free cash flow", "INR crore", "Operating cash flow − Capital expenditure", "derived")
def _fcf(x: _Ctx) -> float:
    return x.m("operating_cash_flow") - x.m("capital_expenditure")


@define("capital_employed", "Capital employed", "INR crore", "Total assets − Current liabilities", "derived", _FIN)
def _ce(x: _Ctx) -> float:
    if x.calc.fin.get("current_liabilities", x.fy) is None and x.calc.fin.get("total_equity", x.fy) is not None:
        x.approx = True
        x.notes.append("Current liabilities not reported; capital employed approximated as equity + total debt.")
        return x.m("total_equity") + x.d("total_debt")
    return x.m("total_assets") - x.m("current_liabilities")


@define("eps", "EPS (basic)", "INR", "Reported basic EPS; else Net profit ÷ Shares outstanding", "derived")
def _eps(x: _Ctx) -> float:
    try:
        return x.m("eps_basic")
    except _Missing:
        x.approx = True
        x.notes.append("Reported EPS unavailable; computed from period-end shares (not weighted average).")
        # INR crore / crore shares = INR per share
        return x.div(x.m("net_profit"), x.m("shares_outstanding"), "Shares outstanding")


# ---------------------------------------------------------------------------- growth & margins
@define("revenue_growth", "Revenue growth", "%", "(Revenue_t ÷ Revenue_t−1 − 1) × 100", "growth")
def _rev_g(x: _Ctx) -> float:
    return x.growth("revenue")


@define("net_profit_growth", "Net profit growth", "%", "(Net profit_t ÷ Net profit_t−1 − 1) × 100", "growth")
def _np_g(x: _Ctx) -> float:
    return x.growth("net_profit")


@define("ebitda_growth", "EBITDA growth", "%", "(EBITDA_t ÷ EBITDA_t−1 − 1) × 100", "growth", _FIN)
def _ebitda_g(x: _Ctx) -> float:
    return x.growth("ebitda", derived=True)


@define("ocf_growth", "Operating cash flow growth", "%", "(OCF_t ÷ OCF_t−1 − 1) × 100", "growth")
def _ocf_g(x: _Ctx) -> float:
    return x.growth("operating_cash_flow")


@define("receivables_growth", "Trade receivables growth", "%",
        "(Receivables_t ÷ Receivables_t−1 − 1) × 100", "growth", _FIN)
def _rec_g(x: _Ctx) -> float:
    return x.growth("trade_receivables")


@define("inventory_growth", "Inventory growth", "%", "(Inventory_t ÷ Inventory_t−1 − 1) × 100", "growth", _FIN)
def _inv_g(x: _Ctx) -> float:
    return x.growth("inventory")


@define("debt_growth", "Total debt growth", "%", "(Total debt_t ÷ Total debt_t−1 − 1) × 100", "growth")
def _debt_g(x: _Ctx) -> float:
    return x.growth("total_debt", derived=True)


@define("gross_margin", "Gross margin", "%", "Gross profit ÷ Revenue × 100", "margin", _FIN)
def _gm(x: _Ctx) -> float:
    if x.d("cogs") == 0:
        raise _NotMeaningful("No cost of goods reported (typical of services businesses); gross margin not meaningful.")
    return x.div(x.d("gross_profit"), x.m("revenue"), "Revenue") * 100


@define("ebitda_margin", "EBITDA margin", "%", "EBITDA ÷ Revenue × 100", "margin", _FIN)
def _em(x: _Ctx) -> float:
    return x.div(x.d("ebitda"), x.m("revenue"), "Revenue") * 100


@define("ebit_margin", "EBIT margin", "%", "EBIT ÷ Revenue × 100", "margin", _FIN)
def _ebm(x: _Ctx) -> float:
    return x.div(x.d("ebit"), x.m("revenue"), "Revenue") * 100


@define("net_profit_margin", "Net profit margin", "%", "Net profit ÷ Revenue × 100", "margin")
def _npm(x: _Ctx) -> float:
    return x.div(x.m("net_profit"), x.m("revenue"), "Revenue") * 100


# ---------------------------------------------------------------------------- ratios
@define("current_ratio", "Current ratio", "x", "Current assets ÷ Current liabilities", "liquidity", _FIN)
def _cr(x: _Ctx) -> float:
    return x.div(x.m("current_assets"), x.m("current_liabilities"), "Current liabilities")


@define("quick_ratio", "Quick ratio", "x", "(Current assets − Inventories) ÷ Current liabilities", "liquidity", _FIN)
def _qr(x: _Ctx) -> float:
    return x.div(x.m("current_assets") - x.m("inventory"), x.m("current_liabilities"), "Current liabilities")


@define("debt_to_equity", "Debt-to-equity", "x", "Total debt ÷ Total equity", "leverage")
def _de(x: _Ctx) -> float:
    eq = x.m("total_equity")
    if eq <= 0:
        raise _NotMeaningful(f"Total equity is {eq:,.2f} (≤ 0); debt-to-equity is not meaningful.")
    return x.d("total_debt") / eq


@define("interest_coverage", "Interest coverage", "x", "EBIT ÷ Finance costs", "leverage", _FIN)
def _ic(x: _Ctx) -> float:
    fc = x.m("finance_cost")
    if fc == 0:
        raise _DivZero("No finance cost reported; interest coverage is undefined (effectively debt-free).")
    return x.d("ebit") / fc


@define("net_debt_to_ebitda", "Net debt / EBITDA", "x", "Net debt ÷ EBITDA", "leverage", _FIN)
def _nde(x: _Ctx) -> float:
    e = x.d("ebitda")
    if e <= 0:
        raise _NotMeaningful(f"EBITDA is {e:,.2f} (≤ 0); leverage multiple not meaningful.")
    return x.d("net_debt") / e


@define("roe", "Return on equity", "%", "Net profit ÷ Average total equity × 100", "returns")
def _roe(x: _Ctx) -> float:
    avg = x.avg("total_equity")
    if avg <= 0:
        raise _NotMeaningful("Average equity ≤ 0; ROE not meaningful.")
    return x.m("net_profit") / avg * 100


@define("roce", "Return on capital employed", "%",
        "EBIT ÷ Average capital employed × 100 (CE = Total assets − Current liabilities)", "returns", _FIN)
def _roce(x: _Ctx) -> float:
    avg = x.avg("capital_employed", derived=True)
    if avg <= 0:
        raise _NotMeaningful("Average capital employed ≤ 0; ROCE not meaningful.")
    return x.d("ebit") / avg * 100


@define("roa", "Return on assets", "%", "Net profit ÷ Average total assets × 100", "returns")
def _roa(x: _Ctx) -> float:
    return x.div(x.m("net_profit"), x.avg("total_assets"), "Average total assets") * 100


@define("asset_turnover", "Asset turnover", "x", "Revenue ÷ Average total assets", "efficiency", _FIN)
def _at(x: _Ctx) -> float:
    return x.div(x.m("revenue"), x.avg("total_assets"), "Average total assets")


@define("inventory_turnover", "Inventory turnover", "x", "COGS ÷ Average inventory", "efficiency", _FIN)
def _it(x: _Ctx) -> float:
    avg = x.avg("inventory")
    if avg == 0:
        raise _DivZero("Average inventory is zero (no inventory carried).")
    cogs = x.d("cogs")
    if cogs <= 0:
        raise _NotMeaningful("COGS ≤ 0; inventory turnover not meaningful.")
    return cogs / avg


@define("receivables_turnover", "Receivables turnover", "x", "Revenue ÷ Average trade receivables",
        "efficiency", _FIN)
def _rt(x: _Ctx) -> float:
    return x.div(x.m("revenue"), x.avg("trade_receivables"), "Average trade receivables")


@define("dso", "Days sales outstanding", "days", "Closing trade receivables ÷ Revenue × 365", "efficiency", _FIN)
def _dso(x: _Ctx) -> float:
    return x.div(x.m("trade_receivables"), x.m("revenue"), "Revenue") * 365


@define("dio", "Days inventory outstanding", "days", "Closing inventory ÷ COGS × 365", "efficiency", _FIN)
def _dio(x: _Ctx) -> float:
    cogs = x.d("cogs")
    if cogs <= 0:
        raise _NotMeaningful("COGS ≤ 0; inventory days not meaningful.")
    return x.m("inventory") / cogs * 365


@define("ocf_to_net_profit", "Operating cash flow / Net profit", "x", "Operating cash flow ÷ Net profit",
        "cash_quality")
def _ocf_np(x: _Ctx) -> float:
    np_ = x.m("net_profit")
    if np_ <= 0:
        raise _NotMeaningful(f"Net profit is {np_:,.2f} (≤ 0); cash conversion ratio not meaningful.")
    return x.m("operating_cash_flow") / np_


@define("fcf_margin", "Free cash flow margin", "%", "Free cash flow ÷ Revenue × 100", "cash_quality")
def _fcfm(x: _Ctx) -> float:
    return x.div(x.d("free_cash_flow"), x.m("revenue"), "Revenue") * 100


@define("accruals_ratio", "Accruals ratio (Sloan)", "%",
        "(Net profit − Operating cash flow) ÷ Average total assets × 100", "cash_quality")
def _accr(x: _Ctx) -> float:
    return x.div(x.m("net_profit") - x.m("operating_cash_flow"), x.avg("total_assets"),
                 "Average total assets") * 100


@define("contingent_liabilities_to_equity", "Contingent liabilities / Equity", "%",
        "Contingent liabilities ÷ Total equity × 100", "disclosure")
def _cle(x: _Ctx) -> float:
    eq = x.m("total_equity")
    if eq <= 0:
        raise _NotMeaningful("Total equity ≤ 0.")
    return x.m("contingent_liabilities") / eq * 100


@define("rpt_to_revenue", "Related-party transactions / Revenue", "%",
        "Aggregate related-party transactions ÷ Revenue × 100", "disclosure")
def _rpt(x: _Ctx) -> float:
    return x.div(x.m("related_party_transactions"), x.m("revenue"), "Revenue") * 100


@define("exceptional_to_pbt", "Exceptional items / |PBT|", "%",
        "|Exceptional items| ÷ |Profit before tax| × 100", "disclosure")
def _exc(x: _Ctx) -> float:
    return x.div(abs(x.m("exceptional_items")), abs(x.m("profit_before_tax")), "Profit before tax") * 100


RATIO_GROUPS = {
    "derived": "Derived line items",
    "growth": "Growth",
    "margin": "Margins",
    "liquidity": "Liquidity",
    "leverage": "Leverage & solvency",
    "returns": "Returns",
    "efficiency": "Efficiency",
    "cash_quality": "Cash quality",
    "disclosure": "Disclosure-based",
}
