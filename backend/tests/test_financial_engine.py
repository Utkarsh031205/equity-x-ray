"""Ratio calculations checked against hand-computed values (worked figures in comments)."""
import pytest

from app.financial_engine.calculator import (
    APPROXIMATE,
    DIV_ZERO,
    INSUFFICIENT,
    NOT_APPLICABLE,
    NOT_MEANINGFUL,
    VALID,
    Calculator,
)
from app.financial_engine.dataset import CompanyFinancials
from app.financial_engine.validation import validate_period, validation_status

FY23 = dict(
    revenue=1000, other_income=20, cost_of_materials=500, purchases_stock_in_trade=50, change_in_inventories=-10,
    employee_expense=100, other_expenses=150, depreciation=40, finance_cost=30, exceptional_items=0,
    profit_before_tax=160, tax_expense=40, net_profit=120, eps_basic=12,
    total_assets=2000, current_assets=800, cash_and_equivalents=100, current_investments=50,
    trade_receivables=200, inventory=250, current_liabilities=400, trade_payables=150,
    short_term_borrowings=100, long_term_borrowings=300, total_equity=1000, non_controlling_interest=0,
    total_liabilities=1000, operating_cash_flow=150, investing_cash_flow=-100, financing_cash_flow=-40,
    capital_expenditure=90,
)
FY24 = dict(
    revenue=1200, other_income=25, cost_of_materials=600, purchases_stock_in_trade=60, change_in_inventories=-20,
    employee_expense=120, other_expenses=180, depreciation=45, finance_cost=35, exceptional_items=-10,
    profit_before_tax=195, tax_expense=50, net_profit=145, eps_basic=14.5,
    total_assets=2300, current_assets=950, cash_and_equivalents=120,  # current_investments deliberately missing
    trade_receivables=300, inventory=280, current_liabilities=450, trade_payables=170,
    short_term_borrowings=150, long_term_borrowings=350, total_equity=1100, non_controlling_interest=0,
    total_liabilities=1200, operating_cash_flow=130, investing_cash_flow=-110, financing_cash_flow=0,
    capital_expenditure=110,
)


@pytest.fixture
def calc():
    return Calculator(CompanyFinancials.from_dict({2023: FY23, 2024: FY24}))


@pytest.mark.parametrize("code,expected", [
    ("cogs", 640.0),                      # 600 + 60 − 20
    ("gross_profit", 560.0),
    ("gross_margin", 46.666667),          # 560 / 1200
    ("ebitda", 260.0),                    # 1200 − 640 − 120 − 180
    ("ebitda_margin", 21.666667),
    ("ebit", 215.0),                      # 260 − 45
    ("total_debt", 500.0),
    ("free_cash_flow", 20.0),             # 130 − 110
    ("fcf_margin", 1.666667),
    ("current_ratio", 2.111111),          # 950 / 450
    ("quick_ratio", 1.488889),            # (950 − 280) / 450
    ("debt_to_equity", 0.454545),         # 500 / 1100
    ("interest_coverage", 6.142857),      # 215 / 35
    ("roe", 13.809524),                   # 145 / avg(1000, 1100)
    ("roce", 12.463768),                  # 215 / avg(1600, 1850)
    ("roa", 6.744186),                    # 145 / avg(2000, 2300)
    ("asset_turnover", 0.558140),         # 1200 / 2150
    ("inventory_turnover", 2.415094),     # 640 / avg(250, 280)
    ("receivables_turnover", 4.8),        # 1200 / avg(200, 300)
    ("dso", 91.25),                       # 300 / 1200 × 365
    ("ocf_to_net_profit", 0.896552),      # 130 / 145
    ("revenue_growth", 20.0),
    ("net_profit_growth", 20.833333),
    ("receivables_growth", 50.0),
    ("accruals_ratio", 0.697674),         # (145 − 130) / 2150
    ("net_profit_margin", 12.083333),
    ("exceptional_to_pbt", 5.128205),     # 10 / 195
])
def test_ratio_values(calc, code, expected):
    r = calc.compute(code, 2024)
    assert r.value == pytest.approx(expected, rel=1e-5), (code, r)
    assert r.status in (VALID, APPROXIMATE)
    assert r.formula and r.unit and r.period_end is not None


def test_inputs_carry_provenance(calc):
    r = calc.compute("roe", 2024)
    assert r.inputs["net_profit"]["value"] == 145
    assert r.inputs["net_profit"]["fiscal_year"] == 2024
    assert r.inputs["total_equity[FY2023]"]["value"] == 1000
    assert r.inputs["net_profit"]["source"] == "test fixture"


def test_missing_optional_item_is_disclosed_not_silent(calc):
    r = calc.compute("net_debt", 2024)
    assert r.value == pytest.approx(380.0)  # 500 − 120, current investments missing
    assert r.status == APPROXIMATE
    assert "Current investments not reported" in r.note


def test_first_year_average_uses_closing_balance_flagged(calc):
    r = calc.compute("roe", 2023)
    assert r.value == pytest.approx(12.0)
    assert r.status == APPROXIMATE and "closing balance" in r.note


def test_growth_needs_prior_year(calc):
    r = calc.compute("revenue_growth", 2023)
    assert r.value is None and r.status == INSUFFICIENT


def test_missing_input_never_becomes_zero():
    d = dict(FY24)
    del d["employee_expense"]
    c = Calculator(CompanyFinancials.from_dict({2024: d}))
    for code in ("ebitda", "ebitda_margin", "ebit", "interest_coverage", "roce"):
        r = c.compute(code, 2024)
        assert r.value is None and r.status == INSUFFICIENT, code


def test_division_by_zero_and_not_meaningful():
    d = dict(FY24, finance_cost=0, total_equity=-50)
    c = Calculator(CompanyFinancials.from_dict({2024: d}))
    assert c.compute("interest_coverage", 2024).status == DIV_ZERO
    assert c.compute("debt_to_equity", 2024).status == NOT_MEANINGFUL
    loss = Calculator(CompanyFinancials.from_dict({2024: dict(FY24, net_profit=-20)}))
    assert loss.compute("ocf_to_net_profit", 2024).status == NOT_MEANINGFUL


def test_growth_from_negative_base_not_meaningful():
    c = Calculator(CompanyFinancials.from_dict({2023: dict(FY23, net_profit=-10), 2024: FY24}))
    assert c.compute("net_profit_growth", 2024).status == NOT_MEANINGFUL


def test_services_company_gross_margin_not_meaningful():
    svc = dict(FY24, cost_of_materials=0, purchases_stock_in_trade=0, change_in_inventories=0, inventory=0)
    c = Calculator(CompanyFinancials.from_dict({2023: dict(FY23, inventory=0), 2024: svc}))
    assert c.compute("gross_margin", 2024).status == NOT_MEANINGFUL
    assert c.compute("inventory_turnover", 2024).status == DIV_ZERO


def test_banking_model_marks_industrial_ratios_not_applicable():
    fin = CompanyFinancials.from_dict({2024: FY24})
    fin.statement_model = "banking"
    c = Calculator(fin)
    for code in ("current_ratio", "ebitda_margin", "inventory_turnover"):
        assert c.compute(code, 2024).status == NOT_APPLICABLE
    assert c.compute("roe", 2024).status != NOT_APPLICABLE


def test_validation_passes_on_consistent_statements():
    fin = CompanyFinancials.from_dict({2023: FY23, 2024: FY24})
    assert validate_period(fin, 2024) == []
    assert validation_status(validate_period(fin, 2023)) == "valid"


def test_validation_detects_identity_break_and_negatives():
    fin = CompanyFinancials.from_dict({2024: dict(FY24, total_liabilities=1000, inventory=-5)})
    issues = validate_period(fin, 2024)
    checks = {i.check for i in issues}
    assert "balance_sheet_identity" in checks and "non_negative" in checks
    assert validation_status(issues) == "failed"


def test_validation_detects_pbt_mismatch():
    fin = CompanyFinancials.from_dict({2024: dict(FY24, profit_before_tax=260, net_profit=210)})
    assert any(i.check == "pbt_reconciliation" for i in validate_period(fin, 2024))
