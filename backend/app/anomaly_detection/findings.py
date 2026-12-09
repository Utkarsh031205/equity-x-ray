"""Red-flag finding schema and evidence helpers."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date

from app.financial_engine.calculator import CalcResult, Calculator

SEVERITIES = ("informational", "low", "moderate", "high", "critical")
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}

DISCLAIMER = (
    "An anomaly is a rule-based or statistical indicator that warrants further investigation. "
    "It is not evidence of fraud, misstatement or wrongdoing; legitimate business reasons often explain it."
)


def escalate(sev: str, steps: int = 1) -> str:
    return SEVERITIES[min(len(SEVERITIES) - 1, SEVERITY_RANK[sev] + steps)]


def max_severity(*sevs: str) -> str:
    return max(sevs, key=lambda s: SEVERITY_RANK[s])


@dataclass
class Finding:
    rule_code: str
    category: str  # financial | statistical | ml | peer | governance | data_quality
    title: str
    severity: str
    metric: str | None
    current_value: float | None
    unit: str | None
    methodology: str
    fiscal_year: int | None
    period_end: date | None
    historical_comparison: dict = field(default_factory=dict)
    evidence: list[dict] = field(default_factory=list)
    source_reference: list[dict] = field(default_factory=list)
    potential_explanations: list[str] = field(default_factory=list)
    recommended_investigation: list[str] = field(default_factory=list)
    consolidation: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["period_end"] = self.period_end.isoformat() if self.period_end else None
        d["disclaimer"] = DISCLAIMER
        return d


def evidence_item(r: CalcResult) -> dict:
    return {"code": r.code, "label": r.label, "fiscal_year": r.fiscal_year, "value": r.value, "unit": r.unit,
            "formula": r.formula, "status": r.status, "note": r.note}


def collect_sources(calc: Calculator, results: list[CalcResult]) -> list[dict]:
    """Flatten derived inputs down to the reported line items (statement id + source) they came from."""
    seen: dict[tuple, dict] = {}

    def walk(r: CalcResult, depth: int = 0) -> None:
        if depth > 6:
            return
        for inp in r.inputs.values():
            if "derived" in inp:
                walk(calc.compute(inp["derived"], inp["fiscal_year"]), depth + 1)
            else:
                key = (inp["metric"], inp["fiscal_year"])
                seen.setdefault(key, {"metric": inp["metric"], "label": inp.get("label"),
                                      "fiscal_year": inp["fiscal_year"], "value": inp["value"],
                                      "unit": inp.get("unit"), "statement_id": inp.get("statement_id"),
                                      "source": inp.get("source")})

    for r in results:
        walk(r)
    return sorted(seen.values(), key=lambda s: (s["fiscal_year"], s["metric"]))


def series_dict(calc: Calculator, code: str, upto: int | None = None) -> dict[str, float | None]:
    out = {}
    for r in calc.series(code):
        if upto is not None and r.fiscal_year > upto:
            continue
        out[f"FY{r.fiscal_year}"] = round(r.value, 4) if r.usable else None
    return out
