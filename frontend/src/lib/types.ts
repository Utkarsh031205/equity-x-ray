export type Company = {
  id: number; name: string; nse_symbol: string | null; bse_code: string | null; isin: string | null;
  industry_group: string | null; industry_group_id: number | null; sector: string | null; statement_model: string;
  description: string | null; is_sample: boolean; data_note: string | null;
  latest_fiscal_year: number | null; flag_counts: Record<string, number>; top_severity: string | null;
  documents: number; investigations: number; consolidations?: string[]; exchange?: string | null;
  peers?: { id: number; name: string; symbol: string }[];
};

export type RedFlag = {
  id: number; company_id: number; company_name?: string; company_symbol?: string; category: string; rule_code: string;
  title: string; severity: string; metric: string | null; current_value: number | null; unit: string | null;
  historical_comparison: Record<string, unknown> | null; methodology: string;
  evidence: Record<string, unknown>[]; fiscal_year: number | null; period_end: string | null;
  consolidation: string | null; source_reference: Record<string, unknown>[];
  potential_explanations: string[]; recommended_investigation: string[]; is_sample: boolean; disclaimer: string;
  method?: string; risk_area?: string; why_it_matters?: string | null;
  baseline?: { label: string; value: number; modified_z?: number; p_value?: number } | null;
};

export type Interpretation = {
  investigation_id: string; agent: string; title: string; statement: string; basis: string; severity: string;
  model: string; created_at: string;
};

export type RatioSeries = {
  code: string; label: string; group: string | null; unit: string; formula: string;
  series: { fiscal_year: number; period_end: string; value: number | null; status: string; note: string | null;
    inputs: Record<string, Record<string, unknown>> }[];
};

export type TimelineItem = {
  kind: string; type: string; date: string; title: string; description: string | null; counterparty: string | null;
  source: Record<string, unknown>; is_sample: boolean;
};

export type DocumentInfo = {
  id: number; company_id: number | null; company_name?: string | null; filename: string; sha256: string;
  size_bytes: number; page_count: number | null; doc_type: string | null; doc_type_confidence: number | null;
  fiscal_year: number | null; status: string; error: string | null; extraction_summary: Record<string, unknown> | null;
  embedding_model: string | null; embedded_chunks: number; is_sample: boolean; uploaded_at: string;
};

export type Citation = {
  passage_id?: string; label?: string; chunk_id?: number; document_id: number; document_name: string; page: number;
  section?: string | null; quote?: string; quote_verified?: boolean; is_sample?: boolean;
};
