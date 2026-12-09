"""In-memory, provenance-preserving representation of one company's statements (one consolidation basis)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import pandas as pd


@dataclass
class MetricValue:
    value: float | None
    unit: str = "INR crore"
    statement_id: int | None = None
    source: str | None = None


@dataclass
class PeriodData:
    fiscal_year: int
    period_end: date | None
    metrics: dict[str, MetricValue] = field(default_factory=dict)


@dataclass
class CompanyFinancials:
    company_id: int | None
    consolidation: str
    periods: dict[int, PeriodData] = field(default_factory=dict)
    statement_model: str = "industrial"

    @property
    def years(self) -> list[int]:
        return sorted(self.periods)

    def get(self, metric: str, fy: int) -> MetricValue | None:
        p = self.periods.get(fy)
        if p is None:
            return None
        mv = p.metrics.get(metric)
        if mv is None or mv.value is None:
            return None
        if isinstance(mv.value, float) and math.isnan(mv.value):
            return None
        return mv

    def value(self, metric: str, fy: int) -> float | None:
        mv = self.get(metric, fy)
        return None if mv is None else float(mv.value)

    def period_end(self, fy: int) -> date | None:
        p = self.periods.get(fy)
        return p.period_end if p else None

    def to_frame(self) -> pd.DataFrame:
        """Wide frame: index fiscal_year, columns metric codes, NaN for missing (never 0)."""
        rows = {fy: {k: (None if v.value is None else float(v.value)) for k, v in p.metrics.items()}
                for fy, p in self.periods.items()}
        return pd.DataFrame.from_dict(rows, orient="index").sort_index().astype(float)

    @classmethod
    def from_dict(cls, data: dict[int, dict[str, float | None]], consolidation: str = "consolidated",
                  company_id: int | None = None, source: str = "test fixture") -> CompanyFinancials:
        cf = cls(company_id=company_id, consolidation=consolidation)
        for fy, metrics in data.items():
            cf.periods[fy] = PeriodData(
                fiscal_year=fy, period_end=date(fy, 3, 31),
                metrics={k: MetricValue(v, source=source) for k, v in metrics.items()},
            )
        return cf
