import time

import pytest
from fastapi.testclient import TestClient

from app.llm.gemini_client import set_llm
from tests.fakes import FakeResp, make_client

XBRL = b"""<?xml version="1.0" encoding="UTF-8"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:in-bse-fin="http://example/in-bse-fin"
            xmlns:iso4217="http://www.xbrl.org/2003/iso4217">
  <xbrli:context id="FY"><xbrli:entity><xbrli:identifier scheme="x">X</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:startDate>2024-04-01</xbrli:startDate><xbrli:endDate>2025-03-31</xbrli:endDate></xbrli:period>
  </xbrli:context>
  <xbrli:context id="PY"><xbrli:entity><xbrli:identifier scheme="x">X</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:startDate>2023-04-01</xbrli:startDate><xbrli:endDate>2024-03-31</xbrli:endDate></xbrli:period>
  </xbrli:context>
  <xbrli:context id="I"><xbrli:entity><xbrli:identifier scheme="x">X</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2025-03-31</xbrli:instant></xbrli:period></xbrli:context>
  <xbrli:context id="SEG"><xbrli:entity><xbrli:identifier scheme="x">X</xbrli:identifier>
    <xbrli:segment>dim</xbrli:segment></xbrli:entity>
    <xbrli:period><xbrli:startDate>2024-04-01</xbrli:startDate><xbrli:endDate>2025-03-31</xbrli:endDate></xbrli:period>
  </xbrli:context>
  <xbrli:unit id="INR"><xbrli:measure>iso4217:INR</xbrli:measure></xbrli:unit>
  <in-bse-fin:Symbol>XBRLTEST</in-bse-fin:Symbol>
  <in-bse-fin:NameOfTheCompany>XBRL Test Co (test fixture)</in-bse-fin:NameOfTheCompany>
  <in-bse-fin:NatureOfReportStandaloneConsolidated>Standalone</in-bse-fin:NatureOfReportStandaloneConsolidated>
  <in-bse-fin:DateOfEndOfReportingPeriod>2025-03-31</in-bse-fin:DateOfEndOfReportingPeriod>
  <in-bse-fin:RevenueFromOperations contextRef="FY" unitRef="INR" decimals="-5">12345000000</in-bse-fin:RevenueFromOperations>
  <in-bse-fin:RevenueFromOperations contextRef="PY" unitRef="INR" decimals="-5">11000000000</in-bse-fin:RevenueFromOperations>
  <in-bse-fin:RevenueFromOperations contextRef="SEG" unitRef="INR" decimals="-5">99</in-bse-fin:RevenueFromOperations>
  <in-bse-fin:ProfitLossForPeriod contextRef="FY" unitRef="INR" decimals="-5">1500000000</in-bse-fin:ProfitLossForPeriod>
  <in-bse-fin:Assets contextRef="I" unitRef="INR" decimals="-5">30000000000</in-bse-fin:Assets>
  <in-bse-fin:SomethingUnmapped contextRef="FY" unitRef="INR">1</in-bse-fin:SomethingUnmapped>
</xbrli:xbrl>"""


@pytest.fixture(scope="module")
def client(seeded_db):
    from app.main import app
    with TestClient(app) as c:
        yield c


def test_health_and_search(client):
    assert client.get("/api/health").json()["status"] == "ok"
    res = client.get("/api/companies", params={"q": "kodaline"}).json()["companies"]
    assert res[0]["nse_symbol"] == "DEMO-KODA" and res[0]["is_sample"] is True
    assert client.get("/api/companies", params={"q": "DEMO-VELO"}).json()["companies"][0]["name"].startswith("Velocora")


def test_company_dashboard_endpoints(client):
    cid = client.get("/api/companies", params={"q": "DEMO-SHIL"}).json()["companies"][0]["id"]
    ov = client.get(f"/api/companies/{cid}/overview").json()
    assert ov["latest_fiscal_year"] == 2026 and ov["ratio_cards"] and ov["trend"]
    st = client.get(f"/api/companies/{cid}/statements", params={"consolidation": "standalone"}).json()
    assert st["statements"]["income"] and st["provenance"]["FY2026"]["income"]["is_sample"]
    ratios = client.get(f"/api/companies/{cid}/ratios").json()["ratios"]
    roe = next(r for r in ratios if r["code"] == "roe")
    assert roe["formula"] and roe["series"][0]["inputs"]
    gov = client.get(f"/api/companies/{cid}/governance").json()
    assert any(f["rule_code"] == "auditor_resignation" and f["severity"] == "critical" for f in gov["findings"])
    assert gov["graph"]["nodes"] and gov["graph"]["edges"]
    peers = client.get(f"/api/companies/{cid}/peers").json()
    assert peers["fiscal_year"] and len(peers["companies"]) == 3
    assert client.get("/api/companies/999999").status_code == 404


def test_cross_company_endpoints(client):
    assert client.get("/api/red-flags", params={"min_severity": "high"}).json()["red_flags"]
    m = client.get("/api/methodology").json()
    assert any(t["kind"] == "literature" for t in m["thresholds"])
    assert client.get("/api/dashboard").json()["counts"]["companies"] >= 15
    groups = client.get("/api/industry-groups").json()["groups"]
    auto, it = (next(g for g in groups if g["code"] == c) for c in ("AUTO", "IT"))
    cross = client.post("/api/benchmark", json={"company_ids": [auto["companies"][0]["id"], it["companies"][0]["id"]]}).json()
    assert any("different industry groups" in w for w in cross["warnings"])
    assert client.get("/api/governance/overview").json()["companies"]


def test_events_manual_requires_source(client):
    cid = client.get("/api/companies", params={"q": "DEMO-NIMB"}).json()["companies"][0]["id"]
    bad = client.post("/api/events", json={"company_id": cid, "event_type": "major_contract",
                                           "event_date": "2025-06-01", "title": "No source"})
    assert bad.status_code == 422
    ok = client.post("/api/events", json={"company_id": cid, "event_type": "major_contract",
                                          "event_date": "2025-06-01", "title": "Deal", "source_reference": "memo"})
    assert ok.status_code == 200 and ok.json()["extraction_method"] == "manual"
    assert client.delete(f"/api/events/{ok.json()['id']}").status_code == 200


def test_rule_based_event_extraction_without_llm(client):
    set_llm(None)
    docs = client.get("/api/documents").json()["documents"]
    ann = next(d for d in docs if d["doc_type"] == "corporate_announcement")
    res = client.post(f"/api/documents/{ann['id']}/extract-events").json()
    assert res["method"] == "rule"
    assert any(e["event_type"] == "regulatory_investigation" and e["page"] == 1 for e in res["created"])


def test_upload_validation(client):
    r = client.post("/api/documents", files={"file": ("x.pdf", b"not a pdf", "application/pdf")})
    assert r.status_code == 422


def test_csv_import_rejects_bad_rows_and_accepts_good(client):
    bad = b"symbol,fiscal_year,metric_code,value\nZZTEST,2025,not_a_metric,1\n"
    r = client.post("/api/imports/financials", files={"file": ("x.csv", bad, "text/csv")}, data={"source_name": "t"})
    assert r.status_code == 422
    good = (b"symbol,company_name,fiscal_year,metric_code,value,unit\n"
            b"ZZTEST,ZZ Test Co (test fixture),2025,revenue,\"1,000\",INR lakh\n"
            b"ZZTEST,ZZ Test Co (test fixture),2025,net_profit,(5),INR lakh\n"
            b"ZZTEST,ZZ Test Co (test fixture),2025,inventory,,INR crore\n")
    r = client.post("/api/imports/financials", files={"file": ("x.csv", good, "text/csv")}, data={"source_name": "t"})
    assert r.status_code == 200, r.text
    cid = client.get("/api/companies", params={"q": "ZZTEST"}).json()["companies"][0]["id"]
    st = client.get(f"/api/companies/{cid}/statements").json()["statements"]
    vals = {row["code"]: row["values"]["FY2025"] for rows in st.values() for row in rows}
    assert vals["revenue"] == 10.0 and vals["net_profit"] == -0.05  # lakh -> crore, (x) -> negative
    assert "inventory" not in vals or vals["inventory"] is None     # blank stays missing, never 0


def test_xbrl_import(client):
    r = client.post("/api/imports/xbrl", files={"file": ("f.xml", XBRL, "application/xml")})
    assert r.status_code == 200, r.text
    p = r.json()["parsed"]
    assert p["consolidation"] == "standalone" and p["period_type"] == "annual"
    assert p["metrics"]["revenue"] == 1234.5 and p["metrics"]["total_assets"] == 3000.0
    assert "SomethingUnmapped" in p["unmapped_elements"]


def test_assistant_function_calling_loop(client):
    calls = {"n": 0}

    def handler(model, contents, config):
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResp(function_calls=[{"name": "search_companies", "args": {"query": "Kodaline"}}])
        if calls["n"] == 2:
            return FakeResp(function_calls=[{"name": "screen_companies",
                                             "args": {"screen": "receivables_outpacing_revenue"}}])
        return FakeResp(text="Kodaline (a fictional sample company) shows receivables outpacing revenue [T2].")
    fake, _ = make_client(handler=handler)
    set_llm(fake)
    try:
        r = client.post("/api/assistant/chat", json={"message": "Which companies have receivables growing faster "
                                                                "than revenue?"}).json()
    finally:
        set_llm(None)
    assert r["grounded"] and [c["tool"] for c in r["citations"]] == ["search_companies", "screen_companies"]
    matches = r["tool_calls"][1]["result"]["matches"]
    assert any(m["symbol"] == "DEMO-KODA" for m in matches)
    hist = client.get(f"/api/assistant/sessions/{r['session_id']}").json()["messages"]
    assert [m["role"] for m in hist] == ["user", "assistant"]


def test_assistant_without_llm(client):
    set_llm(None)
    r = client.post("/api/assistant/chat", json={"message": "hello"}).json()
    assert r["llm_status"] == "not_configured" and not r["grounded"]


def test_investigation_api_flow_and_pdf(client):
    set_llm(None)
    cid = client.get("/api/companies", params={"q": "DEMO-GAUR"}).json()["companies"][0]["id"]
    inv = client.post("/api/investigations", json={"company_id": cid, "investigation_type": "forensic",
                                                   "question": "Are exceptional items flattering profit?"}).json()
    for _ in range(120):
        d = client.get(f"/api/investigations/{inv['id']}").json()
        if d["status"] in ("completed", "partial", "failed"):
            break
        time.sleep(0.25)
    assert d["status"] == "partial" and d["report"]
    assert {a["name"] for a in d["agents"]} >= {"orchestrator", "forensic_investigation", "synthesis"}
    pdf = client.get(f"/api/investigations/{inv['id']}/report.pdf")
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    assert client.post(f"/api/investigations/{inv['id']}/resume").status_code == 409  # not interrupted
    assert any(i["id"] == inv["id"] for i in client.get("/api/investigations").json()["investigations"])


def test_usage_and_settings(client):
    s = client.get("/api/settings").json()
    assert "gemini_configured" in s and "api_key" not in str(s).lower()
    u = client.get("/api/usage").json()
    assert "limits" in u and "today" in u


def test_unavailable_consolidation_basis_rejected(client):
    # DEMO-TRIK has only consolidated statements (standalone=False in the sample profile)
    cid = client.get("/api/companies", params={"q": "DEMO-TRIK"}).json()["companies"][0]["id"]
    assert client.get(f"/api/companies/{cid}").json()["consolidations"] == ["consolidated"]
    r = client.post("/api/investigations", json={"company_id": cid, "investigation_type": "peer",
                                                 "consolidation": "standalone"})
    assert r.status_code == 422 and "available basis: consolidated" in r.json()["detail"]


def test_investigation_with_no_runnable_agents_spends_no_llm_calls(seeded_db):
    from app.agents import runner
    from app.database.models import Company, Investigation, InvestigationAgent
    from app.database.session import SessionLocal
    db = SessionLocal()
    c = Company(name="Empty Co (test fixture)", nse_symbol="ZZEMPTY", is_sample=True)
    db.add(c)
    db.commit()
    inv_id = runner.create_investigation(c.id, "full", None)
    runner.run_investigation(inv_id)
    db.expire_all()
    inv = db.get(Investigation, inv_id)
    agents = {a.agent_name: a.llm_status for a in db.query(InvestigationAgent).filter_by(investigation_id=inv_id)}
    db.close()
    assert inv.status == "failed" and "No agent could run" in inv.error
    assert agents == {"orchestrator": "not_needed", "synthesis": "not_needed"}


def test_watchlist_roundtrip(client):
    cid = client.get("/api/companies", params={"q": "DEMO-KODA"}).json()["companies"][0]["id"]
    assert client.post("/api/watchlist", json={"company_id": cid}).json()["watched"]
    client.post("/api/watchlist", json={"company_id": cid})  # idempotent
    rows = client.get("/api/watchlist").json()["companies"]
    assert [r["id"] for r in rows].count(cid) == 1 and rows[0]["risk_summary"] and rows[0]["latest_fiscal_year"]
    assert cid in client.get("/api/dashboard").json()["watched_ids"]
    client.delete(f"/api/watchlist/{cid}")
    assert cid not in [r["id"] for r in client.get("/api/watchlist").json()["companies"]]


def test_red_flag_detail_and_metadata(client):
    flags = client.get("/api/red-flags", params={"min_severity": "high"}).json()["red_flags"]
    f = next(x for x in flags if x["category"] == "financial")
    assert f["method"] == "Rule-based" and f["risk_area"] != "Other" and f["why_it_matters"]
    d = client.get(f"/api/red-flags/{f['id']}").json()
    assert d["company_name"] and isinstance(d["interpretations"], list)
    peer = client.get("/api/red-flags", params={"category": "peer", "latest_only": "false"}).json()["red_flags"]
    assert peer and peer[0]["baseline"]["label"] == "Peer median"
    assert client.get("/api/red-flags/999999").status_code == 404


def test_overview_has_chart_series_and_dashboard_extras(client):
    cid = client.get("/api/companies", params={"q": "DEMO-VELO"}).json()["companies"][0]["id"]
    t = client.get(f"/api/companies/{cid}/overview").json()["trend"][-1]
    assert {"roce", "roe", "debt_to_equity", "net_profit_margin", "interest_coverage"} <= set(t)
    d = client.get("/api/dashboard").json()
    assert "recent_documents" in d and "investigations_completed" in d["counts"]
    g = client.get(f"/api/companies/{cid}/governance").json()["series"]
    assert g["contingent_liabilities"] and g["related_party_transactions"]
