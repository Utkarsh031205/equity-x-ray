# EquityX-Ray

Forensic equity research for Indian listed companies (NSE/BSE): deterministic financial analysis, hybrid
red-flag detection (rules + statistics + Isolation Forest + peer outliers), governance intelligence, document
RAG with verified page citations, and a LangGraph multi-agent investigation workflow on a single Gemini model.

> **Data notice.** The database holds **19 real NSE companies** (summary financials from Screener.in, educational
> use; see docs/DATA_SOURCES.md) and **15 fictional SAMPLE companies** (synthetic, badged “SAMPLE”, with planted
> forensic patterns for testing). The two sets never share peer groups or ML baselines.
> Red flags are indicators for further investigation, **not evidence of fraud**. Nothing here is investment advice.

## Quick start (local, macOS/Homebrew)

Prerequisites: PostgreSQL 16+ with pgvector, Python 3.12 + [uv](https://docs.astral.sh/uv/), Node 20.9+.

```bash
brew install postgresql@17 pgvector && brew services start postgresql@17
createdb equityxray && createdb equityxray_test

cp .env.example .env            # add GEMINI_API_KEY (optional — see below)

cd backend
uv sync
uv run python -m app.ingestion.seed          # schema + sample companies + sample PDFs (idempotent)
uv run uvicorn app.main:app --port 8000

cd ../frontend
npm install
npm run dev                                   # http://localhost:3000
```

### Docker

```bash
cp .env.example .env
docker compose up -d --build
docker compose run --rm seed                  # load the sample dataset
```

(The compose file uses `pgvector/pgvector:pg17`. It was written but **not executed** in the development
environment, which had no Docker.)

### Gemini configuration

All LLM work goes through one client (`backend/app/llm/gemini_client.py`) using `GEMINI_MODEL`
(default `gemini-3.8-flash`; `gemini-2.5-flash` is no longer offered to new keys. During testing 3.8 was overloaded, so the working `.env` uses `gemini-3.5-flash`); embeddings use `GEMINI_EMBEDDING_MODEL`. Set the quota knobs in `.env` from your
own AI Studio quota page — they are not hard-coded.

**Without a key the application still works**: every deterministic analysis runs, document search falls back to
Postgres full-text, investigations complete with clearly labelled deterministic summaries, and the assistant
explains that it is unavailable. The live path has been verified end to end: a full investigation on Bajaj Auto with
`gemini-3.5-flash` used 5 calls and about 17k tokens.

## What is where

| Module | Backend | Frontend |
|---|---|---|
| A. Company explorer | `services/company_service.py`, `api/companies.py` | `/companies`, `/companies/[id]?tab=…` |
| Watchlist | `api/workspace.py` (`watchlist_items` table) | `/watchlist`, dashboard |
| B. Financial engine | `financial_engine/` (`calculator.py`: 40+ metrics with formula, inputs, period, unit, status) | `/analysis`, company tabs |
| C. Red flags | `anomaly_detection/` (`rules.py`, `statistical.py`, `ml.py`, `peer.py`, `thresholds.py`) | `/red-flags` (incl. methodology) |
| D. Governance | `services/governance_service.py`, `entities`/`entity_relationships` tables (Neo4j-ready) | `/governance` |
| E. Documents & RAG | `document_intelligence/` (extract → classify → disclosures → chunk → embed → hybrid retrieve → cited QA) | `/documents`, `/documents/[id]` |
| F. Benchmarking | `services/benchmark_service.py` | `/benchmarking` |
| G. Events | `services/events_service.py` (manual, LLM extraction, rule fallback) | `/events` |
| H. Assistant | `agents/assistant.py` (Gemini function calling over tools) | `/assistant` |
| Agents | `agents/graph.py` (LangGraph), `specialists.py`, `tools.py`, `prompts.py`, `schemas.py`, `runner.py` | `/investigations/*` |
| Reports | `services/report_service.py` (JSON + ReportLab PDF) | Export button on an investigation |
| Usage & quota | `llm/gemini_client.py`, `api_usage_logs` table | `/settings` |
| Import | `ingestion/importer.py` (CSV/JSON), `ingestion/xbrl.py` | `/settings` → Data import |

Architecture, caching layers and design decisions: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
Data sourcing and licensing: [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).
Validation results: [docs/TESTING.md](docs/TESTING.md).

## Tests

```bash
cd backend && uv run pytest          # 93 tests; uses the equityxray_test database, never the real API
cd frontend && npx tsc --noEmit && npx eslint src && npm run build
```

## Known limitations

- Real-company data is summary-level (no current assets/liabilities, inventory, contingent liabilities, RPTs); the sample set exercises the full schema. Banks/NBFCs have a `banking` statement model that
  marks industrial ratios not applicable, but no bank-specific ratios (NIM, GNPA, CASA) are implemented yet.
- XBRL element mapping follows Ind AS results taxonomy names and must be validated against real filings.
- OCR requires the optional extra: `uv sync --extra ocr` (PaddleOCR is large). Without it, scanned pages are
  marked `ocr_required`.
- Schema is created with `create_all`; add Alembic migrations before production use with persistent data.
- Detection precision/recall is measured on the synthetic dataset only (see docs/TESTING.md).
- Single-user; enable `API_ACCESS_TOKEN` for a shared deployment and add real user auth for multi-user use.
