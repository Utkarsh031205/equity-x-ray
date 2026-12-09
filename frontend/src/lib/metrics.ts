/** Plain-language explanations shown in KPI tooltips. Static educational text — not data. */
export const METRIC_HELP: Record<string, { what: string; read: string; higherBetter: boolean }> = {
  revenue_growth: { what: "Year-on-year change in revenue from operations.", read: "Sustained growth with stable margins is healthy; growth funded by receivables is not.", higherBetter: true },
  ebitda_margin: { what: "EBITDA ÷ revenue — operating profitability before depreciation, interest and tax.", read: "Compare with peers; falling margins signal cost or pricing pressure.", higherBetter: true },
  net_profit_margin: { what: "Net profit ÷ revenue.", read: "Affected by interest, tax and one-offs; check against EBITDA margin.", higherBetter: true },
  roce: { what: "EBIT ÷ average capital employed.", read: "Return earned on all long-term capital; should exceed the cost of capital.", higherBetter: true },
  roe: { what: "Net profit ÷ average shareholders' equity.", read: "High ROE driven by leverage is riskier than ROE driven by margins.", higherBetter: true },
  debt_to_equity: { what: "Total borrowings ÷ shareholders' equity.", read: "Higher means more financial risk; norms differ by industry.", higherBetter: false },
  interest_coverage: { what: "EBIT ÷ finance costs.", read: "Below ~3x leaves little buffer; below 1x operating profit does not cover interest.", higherBetter: true },
  current_ratio: { what: "Current assets ÷ current liabilities.", read: "Short-term liquidity; very high values can mean idle working capital.", higherBetter: true },
  ocf_to_net_profit: { what: "Operating cash flow ÷ net profit.", read: "Persistently below 1 means reported profit is not converting to cash.", higherBetter: true },
  fcf_margin: { what: "(Operating cash flow − capex) ÷ revenue.", read: "Cash left after investment; negative values need external funding.", higherBetter: true },
};
