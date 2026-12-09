"""Parser test on a minimal hand-built page in Screener's table layout (no third-party data is committed)."""
import pytest

from app.financial_engine.calculator import APPROXIMATE, VALID, Calculator
from app.financial_engine.dataset import CompanyFinancials
from app.ingestion.screener import parse_page


def _table(section, head, rows):
    th = "".join(f"<th>{h}</th>" for h in head)
    body = "".join("<tr><td>" + name + "</td>" + "".join(f"<td>{v}</td>" for v in vals) + "</tr>"
                   for name, vals in rows)
    return f'<section id="{section}"><table class="data-table"><thead><tr><th></th>{th}</tr></thead>' \
           f"<tbody>{body}</tbody></table></section>"


HEAD = ["Dec 2023", "Mar 2024", "Mar 2025", "TTM"]
PAGE = "<title>Test Co Ltd share price | About</title>" + _table("profit-loss", HEAD, [
    ("Sales +", ["900", "1,000", "1,200", "1,300"]), ("Expenses +", ["700", "800", "900", "950"]),
    ("Other Income +", ["5", "10", "12", "13"]), ("Interest", ["10", "20", "25", "26"]),
    ("Depreciation", ["30", "40", "45", "46"]), ("Profit before tax", ["165", "150", "242", "290"]),
    ("Net Profit +", ["120", "110", "180", "215"]), ("EPS in Rs", ["1", "11.0", "18.0", "21"]),
]) + _table("balance-sheet", ["Mar 2024", "Mar 2025", "Sep 2025"], [
    ("Equity Capital", ["100", "100", "100"]), ("Reserves", ["900", "1,000", "1,050"]),
    ("Borrowings +", ["200", "260", "250"]), ("Total Liabilities", ["1,600", "1,800", "1,850"]),
    ("Fixed Assets +", ["700", "760", "770"]), ("Total Assets", ["1,600", "1,800", "1,850"]),
]) + _table("cash-flow", ["Mar 2024", "Mar 2025"], [
    ("Cash from Operating Activity +", ["150", "-20"]), ("Cash from Investing Activity +", ["-90", "-100"]),
    ("Cash from Financing Activity +", ["-40", "130"]), ("Free Cash Flow", ["100", "-90"]),
]) + _table("ratios", ["Mar 2024", "Mar 2025"], [("Debtor Days", ["73", "91"])])


@pytest.fixture(scope="module")
def parsed():
    return parse_page(PAGE, "TESTCO")


def test_only_march_annual_columns_used(parsed):
    assert parsed["name"] == "Test Co Ltd"
    assert [p["fiscal_year"] for p in parsed["periods"]] == [2024, 2025]
    assert {"Dec 2023", "TTM", "Sep 2025"} <= set(parsed["skipped_columns"])


def test_mapping_and_labelled_arithmetic(parsed):
    m = parsed["periods"][1]["metrics"]
    assert m["revenue"] == 1200 and m["operating_expenses"] == 900 and m["finance_cost"] == 25
    assert m["total_equity"] == 1100 and m["total_liabilities"] == 700           # 100 + 1,000; 1,800 - 1,100
    assert m["capital_expenditure"] == 70                                        # CFO -20 - FCF -90
    assert m["trade_receivables"] == pytest.approx(91 * 1200 / 365, abs=0.01)    # estimate, labelled
    assert m["operating_cash_flow"] == -20 and m["financing_cash_flow"] == 130   # signs preserved
    assert "ESTIMATED" in parsed["periods"][1]["source_reference"]


def test_summary_level_data_drives_calculator(parsed):
    fin = CompanyFinancials.from_dict({p["fiscal_year"]: p["metrics"] for p in parsed["periods"]})
    c = Calculator(fin)
    e = c.compute("ebitda", 2025)
    assert e.value == 300 and e.status == VALID                                 # revenue - operating expenses
    assert c.compute("total_debt", 2025).value == 260                           # total borrowings fallback
    roce = c.compute("roce", 2025)
    assert roce.status == APPROXIMATE and "equity + total debt" in roce.note
    assert c.compute("current_ratio", 2025).value is None                       # not reported -> not computed
