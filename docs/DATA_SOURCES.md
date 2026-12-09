# Data sources

## What ships with the repository

`backend/app/ingestion/demo_data.py` generates **15 fictional companies** in five industry groups (FY2017–FY2026,
consolidated for all, standalone for five). Every row is flagged `is_sample=true`, and the UI badges it "SAMPLE".
The generator builds internally consistent three-statement models (the balance sheet balances, and cash
reconciles to cash flows). It plants known patterns with ground-truth labels:

| Company (fictional) | Planted pattern |
|---|---|
| Kodaline Infosystems | receivables outpacing revenue, profit up / OCF down, weak cash conversion; auditor emphasis of matter |
| Velocora Motors | debt-funded expansion, interest-coverage collapse, margin compression; promoter pledging |
| Ashvaroop Mobility | inventory build-up |
| Gauravika Foods | recurring exceptional items; profit up while revenue falls |
| Shilaroop Infraprojects | contingent liabilities and RPTs rising; qualified opinion; mid-term auditor resignation; ID exits; pledge |
| Arogyanidhi Pharma | regulatory warning letter, CFO turnover, margin decline |

The sample annual-report PDFs (`ingestion/sample_documents.py`) use figures from the same simulation and carry a
"SAMPLE DOCUMENT – FICTIONAL" banner on every page. One deliberately contains a prompt-injection sentence to test
untrusted-content handling.

## Real companies loaded (19 NSE large-caps)

Imported with `uv run python -m app.ingestion.screener <folder of saved pages>` from Screener.in consolidated
summary pages, fetched once by hand at low request rate for educational use. The raw pages are **not**
committed. Groups: IT (TCS, INFY, WIPRO, HCLTECH), Automobiles (MARUTI, BAJAJ-AUTO, EICHERMOT, HEROMOTOCO),
FMCG (HINDUNILVR, BRITANNIA, DABUR, MARICO), Pharma (SUNPHARMA, DRREDDY, CIPLA), Cement (ULTRACEMCO,
SHREECEM, JKCEMENT, DALBHARAT). These have separate industry groups and a separate Isolation Forest universe from
the sample companies, so real firms are never benchmarked against fictional ones.

Limits of this source (see `app/ingestion/screener.py`): summary-level only. Receivables are **estimated** from
whole-number debtor days. Current assets and liabilities, inventory, tax, contingent liabilities and RPTs are
missing, so the current ratio and several rules do not run. Screener's borrowings likely include Ind AS 116 lease
liabilities (visible as a debt jump around FY2020 at TCS and Infosys). Excluded on purpose: M&M (a consolidated
lending subsidiary distorts auto leverage), and Nestle India and Ambuja Cements (recent year-end changes leave too
few comparable years). Verify any figure against the company's annual report before relying on it.

## Loading real data

| Route | Format | Notes |
|---|---|---|
| CSV / JSON import | long format (`/api/imports/template.csv`) | Units normalised to INR crore; blanks stored as missing; file rejected atomically on any invalid row |
| XBRL import | SEBI/Ind AS results instance documents | Dimensional contexts ignored; unmapped elements reported; **validate mapping against real filings** |
| PDF upload | annual reports, results, auditor reports, announcements | Deduplicated by SHA-256; disclosures located deterministically |
| Manual events | form / API | A source reference or URL is mandatory |

## Candidate public sources (not automated)

- NSE corporate filings (financial results XBRL, shareholding patterns, Reg. 30 announcements)
- BSE corporate announcements and XBRL results
- SEBI orders and regulatory disclosures
- Company annual reports and investor-relations pages

Automated exchange ingestion is deliberately **not** implemented. Exchange websites use anti-bot measures, so
scrapers are fragile, and publicly accessible data is not automatically licensed for redistribution. Record each
import's source and licence in the `data_sources` table (`license_note`). Check the terms of use before
redistributing any third-party data.
