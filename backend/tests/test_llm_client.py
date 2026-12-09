from datetime import UTC, datetime

import pytest
from google.genai import errors as genai_errors
from pydantic import BaseModel
from sqlalchemy import delete, select

from app.database.models import ApiUsageLog
from app.database.session import session_scope
from app.llm.gemini_client import GeminiClient, LLMUnavailable, RateLimiter
from tests.fakes import FakeResp, json_resp, make_client


class Out(BaseModel):
    answer: str
    score: float


def _err(code, msg):
    cls = genai_errors.ClientError if code < 500 else genai_errors.ServerError
    return cls(code, {"error": {"code": code, "message": msg, "status": "X"}})


@pytest.fixture(autouse=True)
def clean_usage(seeded_db):
    with session_scope() as db:
        db.execute(delete(ApiUsageLog))
    yield


def _logs():
    with session_scope() as db:
        return [(r.status, r.input_tokens, r.agent_name) for r in
                db.scalars(select(ApiUsageLog).order_by(ApiUsageLog.id))]


def test_not_configured_raises_gracefully():
    from app.core.config import get_settings
    c = GeminiClient(settings=get_settings())
    assert not c.available
    with pytest.raises(LLMUnavailable) as e:
        c.generate(agent="t", system="s", contents="hi")
    assert e.value.reason == "not_configured"


def test_structured_output_and_usage_logged():
    c, sdk = make_client(script=[json_resp({"answer": "ok", "score": 0.5}, inp=321, out=45)])
    r = c.generate(agent="financial_analysis", system="s", contents="x", schema=Out, investigation_id="inv-1")
    assert r.parsed == Out(answer="ok", score=0.5)
    assert r.usage["input_tokens"] == 321
    assert _logs() == [("success", 321, "financial_analysis")]
    assert sdk.models.calls[0]["model"] == c.model  # model comes from configuration


def test_429_retries_with_backoff_then_succeeds():
    c, sdk = make_client(script=[_err(429, "Resource exhausted. retryDelay: '2s'"), _err(503, "unavailable"),
                                 json_resp({"answer": "ok", "score": 1})])
    r = c.generate(agent="a", system="s", contents="x", schema=Out)
    assert r.parsed.answer == "ok"
    assert [s for s, *_ in _logs()] == ["rate_limited", "error", "success"]


def test_max_three_retries_then_unavailable():
    c, _ = make_client(script=[_err(429, "rate")] * 10)
    with pytest.raises(LLMUnavailable) as e:
        c.generate(agent="a", system="s", contents="x")
    assert e.value.reason == "rate_limited"
    assert len(_logs()) == 4  # 1 attempt + 3 retries


def test_daily_quota_429_is_not_retried():
    c, _ = make_client(script=[_err(429, "Quota exceeded for GenerateRequestsPerDayPerProjectPerModel")])
    with pytest.raises(LLMUnavailable) as e:
        c.generate(agent="a", system="s", contents="x")
    assert e.value.reason == "quota_exhausted" and len(_logs()) == 1


def test_non_retryable_400():
    c, _ = make_client(script=[_err(400, "bad request")])
    with pytest.raises(LLMUnavailable):
        c.generate(agent="a", system="s", contents="x")
    assert len(_logs()) == 1


def test_invalid_structured_output_retried_once():
    c, _ = make_client(script=[FakeResp(text="not json"), json_resp({"answer": "ok", "score": 2})])
    assert c.generate(agent="a", system="s", contents="x", schema=Out).parsed.score == 2


def test_daily_budget_enforced_from_persisted_log():
    c, _ = make_client(script=[json_resp({"answer": "a", "score": 1})] * 5, llm_daily_request_budget=2)
    c.generate(agent="a", system="s", contents="x", schema=Out)
    c.generate(agent="a", system="s", contents="x", schema=Out)
    with pytest.raises(LLMUnavailable) as e:
        c.generate(agent="a", system="s", contents="x", schema=Out)
    assert e.value.reason == "budget_exceeded"


def test_rpm_limiter_waits_for_window():
    now = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        now[0] += s

    lim = RateLimiter(rpm=2, daily_budget=100, kind="generate", clock=lambda: now[0], sleep=sleep,
                      count_today=lambda k, m=None: 0)
    for _ in range(3):
        lim.acquire()
        lim.release()
    assert slept and 59 < slept[0] <= 60.1


def test_function_calls_surface():
    c, _ = make_client(script=[FakeResp(function_calls=[{"name": "search_documents", "args": {"query": "q"}}])])
    from google.genai import types
    decl = types.FunctionDeclaration(name="search_documents", description="d",
                                     parameters_json_schema={"type": "object", "properties": {"query": {"type": "string"}}})
    r = c.generate(agent="a", system="s", contents="x", tools=[decl])
    assert r.function_calls == [{"name": "search_documents", "args": {"query": "q"}, "id": None}]
    assert datetime.now(UTC)  # sanity


def test_missing_model_fails_fast_and_is_not_called_again():
    c, sdk = make_client(script=[_err(404, "models/x is no longer available")])
    for _ in range(2):
        with pytest.raises(LLMUnavailable) as e:
            c.generate(agent="a", system="s", contents="x")
        assert e.value.reason == "model_unavailable"
    assert len(sdk.models.calls) == 1  # second call short-circuits without spending a request


def test_daily_quota_stops_further_calls_in_same_investigation():
    c, sdk = make_client(script=[_err(429, "Generate content requests per day limit exceeded"),
                                 json_resp({"answer": "x", "score": 1})])
    for _ in range(2):
        with pytest.raises(LLMUnavailable) as e:
            c.generate(agent="a", system="s", contents="x", schema=Out, investigation_id="inv-q")
        assert e.value.reason == "quota_exhausted"
    assert len(sdk.models.calls) == 1  # second call never reached the API
    assert c.generate(agent="a", system="s", contents="x", schema=Out, investigation_id="other").parsed.answer == "x"
