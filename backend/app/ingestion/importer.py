"""Manual financial-data import (CSV long format or JSON). Values are normalised to INR crore.

CSV columns (header row required):
    symbol, fiscal_year, metric_code, value, [period_end], [consolidation], [unit], [source_reference],
    [company_name], [period_type]
Empty `value` cells are stored as NULL ("not reported"), never as zero.
"""
from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Company, CompanyIdentifier, DataSource
from app.financial_engine.metrics import METRICS
from app.services.financial_service import compute_and_store_ratios, upsert_period

UNIT_TO_CRORE = {"inr": 1e-7, "rupees": 1e-7, "inr thousand": 1e-4, "inr lakh": 1e-2, "inr lakhs": 1e-2,
                 "inr million": 0.1, "inr crore": 1.0, "crore": 1.0, "inr billion": 100.0}
NON_MONETARY = {"eps_basic", "shares_outstanding"}


class ImportErrorReport(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors[:5]))
        self.errors = errors


def _num(v) -> float | None:
    if v is None:
        return None
    s = str(v).strip().replace(",", "")
    if s in ("", "-", "na", "n/a", "NA", "null", "None"):
        return None
    if s.startswith("(") and s.endswith(")"):  # accounting negatives
        s = "-" + s[1:-1]
    return float(s)


def _convert(code: str, value: float | None, unit: str) -> float | None:
    if value is None or code in NON_MONETARY:
        return value
    factor = UNIT_TO_CRORE.get(unit.strip().lower())
    if factor is None:
        raise ValueError(f"unknown unit '{unit}' (use one of {sorted(UNIT_TO_CRORE)})")
    return round(value * factor, 4)


def _company(db: Session, symbol: str, name: str | None) -> Company:
    c = db.scalar(select(Company).where(Company.nse_symbol == symbol))
    if c is None:
        ident = db.scalar(select(CompanyIdentifier).where(CompanyIdentifier.value == symbol))
        c = db.get(Company, ident.company_id) if ident else None
    if c is None:
        if not name:
            raise ValueError(f"Company '{symbol}' not found; provide company_name to create it.")
        c = Company(name=name, nse_symbol=symbol, is_sample=False)
        db.add(c)
        db.flush()
        db.add(CompanyIdentifier(company_id=c.id, scheme="NSE", value=symbol))
    return c


def import_rows(db: Session, rows: list[dict], source_name: str, source_type: str = "csv_import",
                license_note: str | None = None) -> dict:
    errors: list[str] = []
    grouped: dict[tuple, dict] = defaultdict(dict)
    meta: dict[tuple, dict] = {}
    for i, r in enumerate(rows, start=2):
        try:
            code = (r.get("metric_code") or "").strip()
            if code not in METRICS:
                raise ValueError(f"unknown metric_code '{code}'")
            fy = int(r["fiscal_year"])
            pe = date.fromisoformat(r["period_end"]) if r.get("period_end") else date(fy, 3, 31)
            cons = (r.get("consolidation") or "consolidated").strip().lower()
            if cons not in ("consolidated", "standalone"):
                raise ValueError("consolidation must be consolidated|standalone")
            unit = r.get("unit") or "INR crore"
            key = ((r.get("symbol") or "").strip(), fy, pe, cons, (r.get("period_type") or "annual").strip())
            if not key[0]:
                raise ValueError("symbol is required")
            grouped[key][code] = _convert(code, _num(r.get("value")), unit)
            meta[key] = {"name": r.get("company_name"), "ref": r.get("source_reference")}
        except (ValueError, KeyError, TypeError) as e:
            errors.append(f"row {i}: {e}")
    if errors:
        raise ImportErrorReport(errors)
    src = DataSource(name=source_name, source_type=source_type, license_note=license_note)
    db.add(src)
    db.flush()
    results, touched = [], set()
    for (symbol, fy, pe, cons, ptype), metrics in grouped.items():
        c = _company(db, symbol, meta[(symbol, fy, pe, cons, ptype)]["name"])
        res = upsert_period(db, c, fiscal_year=fy, period_end=pe, consolidation=cons, metrics=metrics, source=src,
                            period_type=ptype, source_reference=meta[(symbol, fy, pe, cons, ptype)]["ref"])
        results.append({"symbol": symbol, "fiscal_year": fy, "consolidation": cons, **res})
        touched.add((c.id, cons))
    for cid, cons in touched:
        compute_and_store_ratios(db, cid, cons)
    db.commit()
    return {"periods": len(results), "results": results, "data_source_id": src.id,
            "note": "Run red-flag recomputation to refresh detection (it is universe-wide)."}


def parse_csv(data: bytes) -> list[dict]:
    text = data.decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def parse_json(data: bytes) -> list[dict]:
    """{"symbol": "...", "company_name": "...", "periods": [{"fiscal_year": 2024, "consolidation": "...",
    "unit": "INR crore", "source_reference": "...", "metrics": {"revenue": 123, ...}}]}"""
    doc = json.loads(data)
    rows = []
    for p in doc.get("periods", []):
        for code, v in p.get("metrics", {}).items():
            rows.append({"symbol": doc.get("symbol"), "company_name": doc.get("company_name"),
                         "fiscal_year": p.get("fiscal_year"), "period_end": p.get("period_end"),
                         "consolidation": p.get("consolidation"), "unit": p.get("unit"), "metric_code": code,
                         "value": v, "source_reference": p.get("source_reference")})
    return rows


def template_csv() -> str:
    lines = ["symbol,company_name,fiscal_year,period_end,consolidation,unit,metric_code,value,source_reference"]
    for code, m in METRICS.items():
        lines.append(f"MYCO,My Company Ltd,2025,2025-03-31,consolidated,"
                     f"{'INR crore' if m.unit == 'INR crore' else m.unit},{code},,Annual Report FY2025 p.__")
    return "\n".join(lines) + "\n"
