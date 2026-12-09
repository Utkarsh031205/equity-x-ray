# Testing & validation

`cd backend && uv run pytest`. There are 88 tests, all passing at the time of writing. They run against the
`equityxray_test` database, and the suite forces the Gemini key off, so tests never call the real API. LLM
behaviour is exercised with a fake of the google-genai SDK surface (`tests/fakes.py`).

| Area | File | What is verified |
|---|---|---|
| Ratio accuracy | `test_financial_engine.py` | 27 ratios against hand-computed values (worked figures in comments); provenance of inputs; missing inputs never become zero; division-by-zero / negative-denominator / not-applicable statuses; average-vs-closing approximation flagged; accounting-identity validation |
| Red flags | `test_detection.py` | precision/recall on planted patterns; finding schema (methodology, evidence, sources, explanations, disclaimer); clean company raises no rule flags; Isolation Forest runs on the universe |
| LLM client | `test_llm_client.py` | structured output parsing; usage-metadata token logging; 429/5xx retry with backoff; max 3 retries; daily-quota 429 not retried; persisted daily budget; RPM window; invalid JSON retried once; function calls |
| Documents & RAG | `test_documents.py` | PDF validation; disclosure pages; SHA-256 cache; lexical retrieval returns the exact page; hallucinated citation ids dropped; quotes verified verbatim; pages come from the DB; prompt-injection text wrapped as untrusted data; chunks never cross pages; scanned pages flagged |
| Agents | `test_agents.py` | no-LLM degraded run completes with a labelled fallback and PDF; full run uses 6–9 LLM calls; invalid evidence ids removed / marked unsupported; re-run on unchanged data makes **0** LLM calls (agent cache); interrupted run resumes from the LangGraph checkpoint without re-planning; one failing agent does not stop the investigation; tool permissions enforced |
| Screener import | `test_screener_import.py` | March-only columns, mapping, labelled arithmetic/estimates, summary-level data drives EBITDA/debt/ROCE fallbacks |
| API | `test_api.py` | search, dashboards, statements (standalone vs consolidated), ratios with inputs, governance, peers, cross-industry warning, events require sources, rule-based event extraction, CSV import (unit conversion, accounting negatives, blank-not-zero, atomic rejection), XBRL import, assistant function-calling loop, investigation lifecycle + PDF |

## Metrics

| Metric | Value | Caveat |
|---|---|---|
| Rule precision (planted patterns) | **0.78** (35 TP / 10 FP) | Synthetic data built by the same author as the rules; optimistic. The false positives are single-year profit-up/OCF-down divergences caused by simulated working-capital noise. |
| Rule recall (planted patterns) | **1.00** (0 FN) | Same caveat. After the first evaluation two label sets were corrected because the planted mechanism implied different years: Velocora interest coverage FY2024–26 → FY2023–25 (coverage recovers in FY2026 once the planted debt surge ends), and Kodaline low cumulative cash conversion gained FY2024. Two rules were also changed for principled reasons, not to fit the data: the margin rule now detects 2-year cumulative declines, and profit-up/OCF-down is skipped when OCF still exceeds profit. |
| Numerical accuracy | 27/27 ratios match hand calculations to 1e-5 relative | |
| Citation correctness | page numbers always resolved from the DB; unverifiable quotes flagged | Measured on sample documents only |
| Tokens per investigation (live) | **12,393 in / 4,792 out, 5 calls, ~2 min** | One measured run: Bajaj Auto, `gemini-3.5-flash`, full type (governance and documents skipped for lack of data; with all 7 agents expect 7–8 calls). `gemini-3.8-flash` returned 503/504 under load during testing, with 18 retried requests and 2/7 agents succeeding. |
| Investigation time (no LLM) | ~0.3 s for a full 7-agent run on sample data | LLM latency dominates once a key is configured |

## Not yet covered

- Extraction accuracy on real (non-synthetic) annual reports and XBRL filings.
- Real-world anomaly precision (needs labelled cases, e.g. companies with later SEBI action vs. matched controls).
- Frontend component tests. The frontend is verified with `tsc`, `eslint`, `next build` and manual headless-browser screenshots.
