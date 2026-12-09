"""Import consolidated summary financials from locally saved Screener.in company pages.

This module only PARSES html files you have saved (it never fetches anything). Screener data is intended for
personal/educational use — check its terms before any redistribution, and verify figures against the company's
annual report before relying on them.

Mapping (Screener summary row -> canonical metric):
  Sales -> revenue; Expenses -> operating_expenses; Other Income -> other_income; Interest -> finance_cost;
  Depreciation -> depreciation; Profit before tax -> profit_before_tax; Net Profit -> net_profit;
  EPS in Rs -> eps_basic; Borrowings -> total_borrowings; Fixed Assets -> ppe_net; Total Assets -> total_assets;
  Cash from Operating/Investing/Financing Activity -> *_cash_flow.
Arithmetic on reported figures (labelled in source_reference):
  total_equity = Equity Capital + Reserves; total_liabilities = Total Liabilities - total_equity;
  capital_expenditure = Cash from Operating Activity - Free Cash Flow.
Estimate (labelled): trade_receivables = Debtor Days x Sales / 365.
Not available from this source (left missing, never zero): current assets/liabilities, inventory, tax,
exceptional items, contingent liabilities, related-party transactions.
Only March year-end annual columns are used so peers compare like-for-like periods.

    uv run python -m app.ingestion.screener <dir-with-SYMBOL.html-files>
"""
from __future__ import annotations

import html
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

SECTIONS = ("profit-loss", "balance-sheet", "cash-flow", "ratios")
SOURCE_URL = "https://www.screener.in/company/{symbol}/consolidated/"
LICENSE = ("Screener.in consolidated summary — personal/educational use; not for redistribution. "
           "Verify against the company's annual report.")
YEARS = 8


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sec = None
        self.in_table = False
        self.cell: str | None = None
        self.cells: list[str] = []
        self.head: list[str] = []
        self.out: dict[str, dict[str, dict[str, str]]] = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "section" and a.get("id") in SECTIONS:
            self.sec, self.head = a["id"], []
            self.out.setdefault(self.sec, {})
        if self.sec and tag == "table" and "data-table" in (a.get("class") or ""):
            self.in_table = True
        if self.in_table and tag == "tr":
            self.cells = []
        if self.in_table and tag in ("td", "th"):
            self.cell = ""

    def handle_endtag(self, tag):
        if self.in_table and tag in ("td", "th") and self.cell is not None:
            self.cells.append(re.sub(r"\s+", " ", self.cell).replace(" ", "").strip().rstrip("+").strip())
            self.cell = None
        if self.in_table and tag == "tr" and self.cells:
            if not self.head and self.cells[0] == "":
                self.head = self.cells[1:]
            elif self.head:
                self.out[self.sec][self.cells[0]] = dict(zip(self.head, self.cells[1:]))
        if tag == "table":
            self.in_table = False
        if tag == "section":
            self.sec = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data


def _num(s: str | None) -> float | None:
    if s is None:
        return None
    s = s.replace(",", "").replace("%", "").strip()
    if s in ("", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_page(text: str, symbol: str) -> dict:
    p = _Tables()
    p.feed(text)
    t = p.out
    m = re.search(r"<title>(.*?) share price", text, re.S)
    name = html.unescape(m.group(1)).strip() if m else symbol
    missing = [s for s in SECTIONS if not t.get(s)]
    if missing:
        raise ValueError(f"{symbol}: page lacks sections {missing} (not a Screener company page?)")

    def row(sec, *labels):
        for lab in labels:
            for k, v in t[sec].items():
                if k.startswith(lab):
                    return v
        return {}

    pl, bs, cf = t["profit-loss"], t["balance-sheet"], t["cash-flow"]
    periods = [h for h in next(iter(pl.values())) if re.fullmatch(r"Mar \d{4}", h)]
    skipped = sorted({h for sec in (pl, bs, cf) for h in next(iter(sec.values()))
                      if not re.fullmatch(r"Mar \d{4}", h)})
    periods = periods[-YEARS:]
    out = []
    for per in periods:
        fy = int(per.split()[1])
        g = lambda sec, *labs: _num(row(sec, *labs).get(per))  # noqa: E731
        eq_cap, reserves = g("balance-sheet", "Equity Capital"), g("balance-sheet", "Reserves")
        equity = None if eq_cap is None or reserves is None else eq_cap + reserves
        tot = g("balance-sheet", "Total Liabilities")
        sales, cfo, fcf = g("profit-loss", "Sales", "Revenue"), g("cash-flow", "Cash from Operating"), g(
            "cash-flow", "Free Cash Flow")
        debtor_days = g("ratios", "Debtor Days")
        metrics = {
            "revenue": sales, "operating_expenses": g("profit-loss", "Expenses"),
            "other_income": g("profit-loss", "Other Income"), "finance_cost": g("profit-loss", "Interest"),
            "depreciation": g("profit-loss", "Depreciation"),
            "profit_before_tax": g("profit-loss", "Profit before tax"), "net_profit": g("profit-loss", "Net Profit"),
            "eps_basic": g("profit-loss", "EPS"),
            "total_equity": equity, "total_borrowings": g("balance-sheet", "Borrowings"),
            "total_liabilities": None if tot is None or equity is None else round(tot - equity, 2),
            "ppe_net": g("balance-sheet", "Fixed Assets"), "total_assets": g("balance-sheet", "Total Assets"),
            "operating_cash_flow": cfo, "investing_cash_flow": g("cash-flow", "Cash from Investing"),
            "financing_cash_flow": g("cash-flow", "Cash from Financing"),
            "capital_expenditure": None if cfo is None or fcf is None else round(cfo - fcf, 2),
            "trade_receivables": None if debtor_days is None or sales is None else round(debtor_days * sales / 365, 2),
        }
        ref = (f"Screener.in consolidated summary, FY ending Mar {fy}. total_equity = equity capital + reserves; "
               "capex = CFO - FCF; trade_receivables ESTIMATED as debtor days x sales / 365.")
        out.append({"fiscal_year": fy, "period_end": f"{fy}-03-31", "metrics": metrics, "source_reference": ref})
    return {"symbol": symbol, "name": name, "periods": out, "skipped_columns": skipped}


def to_rows(parsed: dict) -> list[dict]:
    rows = []
    for p in parsed["periods"]:
        for code, v in p["metrics"].items():
            rows.append({"symbol": parsed["symbol"], "company_name": parsed["name"], "fiscal_year": p["fiscal_year"],
                         "period_end": p["period_end"], "consolidation": "consolidated", "unit": "INR crore",
                         "metric_code": code, "value": v, "source_reference": p["source_reference"]})
    return rows


# Excluded on purpose: M&M (consolidates a large lending subsidiary, distorting auto leverage ratios),
# Nestle India and Ambuja Cements (December year-ends until recently -> too few comparable March years).
# Real-company industry groups are separate from the sample groups so real firms are never benchmarked
# against fictional ones.
REAL_GROUPS = {
    "NSE_IT": ("IT Services", "Information Technology", ["TCS", "INFY", "WIPRO", "HCLTECH"]),
    "NSE_AUTO": ("Automobiles", "Consumer Discretionary", ["MARUTI", "BAJAJ-AUTO", "EICHERMOT", "HEROMOTOCO"]),
    "NSE_FMCG": ("FMCG", "Consumer Staples", ["HINDUNILVR", "BRITANNIA", "DABUR", "MARICO"]),
    "NSE_PHARMA": ("Pharmaceuticals", "Healthcare", ["SUNPHARMA", "DRREDDY", "CIPLA"]),
    "NSE_CEMENT": ("Cement", "Materials", ["ULTRACEMCO", "SHREECEM", "JKCEMENT", "DALBHARAT"]),
}


def import_directory(folder: Path) -> dict:
    from sqlalchemy import select

    from app.database.models import Company, IndustryGroup, PeerRelationship
    from app.database.session import session_scope
    from app.ingestion.importer import import_rows

    report = {"imported": [], "errors": []}
    files = {f.stem.upper().replace("M_M", "M&M"): f for f in folder.glob("*.html")}
    with session_scope() as db:
        for code, (gname, sector, symbols) in REAL_GROUPS.items():
            grp = db.scalar(select(IndustryGroup).where(IndustryGroup.code == code))
            if grp is None:
                grp = IndustryGroup(code=code, name=gname, sector=sector, statement_model="industrial")
                db.add(grp)
                db.flush()
            ids = []
            for sym in symbols:
                f = files.get(sym)
                if f is None:
                    report["errors"].append(f"{sym}: no saved page in {folder}")
                    continue
                try:
                    parsed = parse_page(f.read_text(encoding="utf-8"), sym)
                    res = import_rows(db, to_rows(parsed), source_name=f"Screener.in — {parsed['name']}",
                                      source_type="third_party_summary", license_note=LICENSE)
                except Exception as e:  # report and continue with the next company
                    report["errors"].append(f"{sym}: {e}")
                    continue
                c = db.scalar(select(Company).where(Company.nse_symbol == sym))
                c.industry_group_id, c.is_sample = grp.id, False
                c.website = SOURCE_URL.format(symbol=sym.replace("&", "%26"))
                c.data_note = ("Real NSE-listed company · source: Screener.in consolidated summary (educational use) · "
                               "receivables estimated from debtor days")
                ids.append(c.id)
                report["imported"].append({"symbol": sym, "name": parsed["name"],
                                           "years": [p["fiscal_year"] for p in parsed["periods"]],
                                           "skipped_columns": parsed["skipped_columns"], "periods": res["periods"]})
            for a in ids:
                for b in ids:
                    if a != b and not db.scalar(select(PeerRelationship).where(
                            PeerRelationship.company_id == a, PeerRelationship.peer_company_id == b)):
                        db.add(PeerRelationship(company_id=a, peer_company_id=b, basis="same_industry_group"))
        db.flush()
        from app.services.redflag_service import run_detection
        report["detection"] = run_detection(db)
    return report


if __name__ == "__main__":
    import json

    from app.core.logging import configure_logging

    configure_logging()
    print(json.dumps(import_directory(Path(sys.argv[1])), indent=1, default=str))
