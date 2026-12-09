# EquityX-Ray — Architecture & Implementation Plan

EquityX-Ray is a forensic equity-research platform for Indian listed companies.
Deterministic Python does **all** numbers; a single Gemini model only plans,
retrieves via tools and *interprets* evidence that the deterministic layer produced.

```
┌──────────────────────────── Next.js (frontend/) ────────────────────────────┐
│ Dashboard · Explorer · Financials · Red Flags · Governance · Documents ·    │
│ Benchmarking · Events · Assistant · Investigations · Settings/API usage     │
└───────────────▲─────────────────────────────────────────────────────────────┘
                │ REST (JSON), polling for live agent state
┌───────────────┴──────────────── FastAPI (backend/app/api) ──────────────────┐
│ services/  ── thin orchestration of the engines below, DB persistence       │
│                                                                             │
│ financial_engine/    canonical metrics, ratio calculator (CalcResult with    │
│                      formula, inputs, period, unit, validation status)       │
│ anomaly_detection/   10 rules + modified z-score + rolling trend +           │
│                      Isolation Forest + peer-group robust z                 │
│ document_intelligence/ PDF validate → PyMuPDF → (optional OCR) → classify →  │
│                      disclosure extraction → page-bounded chunks →           │
│                      Gemini embeddings (pgvector) + Postgres FTS → hybrid RAG│
│ agents/              LangGraph: plan → specialists → synthesis → finalize   │
│ llm/                 THE single Gemini client: rate limiter, daily budget,   │
│                      retries/backoff, 429/timeout handling, usage logging    │
│ ingestion/           CSV/JSON importer, XBRL importer, labelled demo dataset│
└───────────────┬─────────────────────────────────────────────────────────────┘
                │ SQLAlchemy 2 (psycopg3)
        PostgreSQL 17 + pgvector  (LangGraph checkpoints live here too)
```

## Key decisions

| Topic | Decision | Why |
|---|---|---|
| LLM | One `GeminiClient` instance, model from `GEMINI_MODEL`. Agents differ only by system prompt, tool allow-list, output schema, iteration cap. | Brief §3 — single model, switchable by env. |
| Embeddings | `GEMINI_EMBEDDING_MODEL` (default `gemini-embedding-001`, 768-d) through the same client/limiter. Retrieval is **hybrid**: Postgres full-text always works; vectors are added when a key is configured. | RAG keeps working (lexically) without a key or when embedding quota is exhausted. |
| Agent token budget | Specialists gather evidence by running their approved tools deterministically, then make **one** structured interpretation call. Document agent uses native function calling (≤2 calls). Plan 1 + specialists ≤6 + synthesis 1 ≈ 6–9 calls. | Brief §6 budget; predictable cost. |
| No key / quota exhausted | Every agent still records its deterministic evidence; LLM interpretation is marked `unavailable` and a deterministic synthesis is produced and labelled as such. | Graceful degradation, never fabricate. |
| Concurrency | Investigations run on a 1-worker background executor; LLM calls are serialized by a global lock + RPM window + persisted daily budget. | Free tier; brief asks for one concurrent request. |
| Resume | LangGraph `PostgresSaver` checkpoints keyed by investigation id; `investigation_agents` rows hold UI-visible state. Interrupted runs are detected on startup and can be resumed. | Brief §5 persistence/resume. |
| Live progress | Frontend polls `/api/investigations/{id}`; states come only from DB rows written by the running graph. | No fake progress. |
| Data | Fictional companies flagged `is_sample=true` (badged "SAMPLE" everywhere) + importers for real data. | Never present fabricated numbers as real. |
| Units | All monetary values stored in **INR crore**; importers normalise rupees/lakh/million. | Indian reporting convention. |
| Banks/NBFCs | Industry groups carry a ratio-applicability profile; inapplicable ratios return status `not_applicable`. | Don't apply industrial ratios to lenders. |
| Graph-readiness | `entities` + `entity_relationships` tables (node/edge shape) for a later Neo4j export. | Brief Module D. |

## Caching layers

1. **Financial data** — statements are persisted once with `content_hash`; ratios persisted with `analysis_version` + input hash, recomputed only when inputs change.
2. **Agent results** — `agent_cache` keyed by `sha256(evidence fingerprint, agent, prompt_version, model, analysis_version)`; mirrored as JSON under `storage/agent_cache/{company_id}/{agent}.json`. If governance evidence changes only the governance agent's key changes.
3. **Documents** — sha256 file hash dedupes uploads; page text, chunks and embeddings (with embedding model id) are stored; re-embedding only if the embedding model changes.

## Phases (executed in order)

1. Foundation — monorepo, config, DB schema, Gemini client, company search.
2. Financial intelligence — engine, ratios, red flags, ML, dashboards.
3. Document intelligence — upload, extraction, chunking, pgvector, RAG with citations.
4. Agentic — LangGraph orchestrator + 5 specialists + synthesis, persistence/resume.
5. Advanced — governance, peers, events, PDF reports, research assistant.
6. Ops — caching, usage dashboard, Docker, tests/validation.

## Known limitations / required configuration

* `GEMINI_API_KEY` is required for LLM interpretation, embeddings and the assistant.
* OCR needs the optional `paddleocr` extra (`uv sync --extra ocr`); without it scanned pages are marked `ocr_required`.
* XBRL element mapping targets the Ind AS / SEBI results taxonomy and must be validated against real filings before relying on it.
* Automated NSE/BSE ingestion is deliberately not implemented (fragile, licensing); see `docs/DATA_SOURCES.md`.
