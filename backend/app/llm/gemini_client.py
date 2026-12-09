"""The ONE LLM integration in EquityX-Ray.

All agents, the research assistant, RAG answering and embeddings go through `GeminiClient`. The model is
read from configuration (`GEMINI_MODEL`); nothing else in the codebase names a model.

Quota protection:
* a global semaphore (LLM_MAX_CONCURRENCY, default 1) — one request in flight;
* a sliding-window requests-per-minute limiter;
* a daily request budget persisted in `api_usage_logs` (survives restarts; Pacific-time day, matching how
  Google resets daily quotas);
* exponential backoff with jitter for 429 / 5xx / timeouts, max LLM_MAX_RETRIES retries, honouring the
  server's `retryDelay` hint; daily-quota 429s are not retried.
Every attempt is logged with the token counts reported by the API's usage metadata.
"""
from __future__ import annotations

import random
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.database.models import ApiUsageLog
from app.database.session import session_scope

log = get_logger(__name__)
PACIFIC = ZoneInfo("America/Los_Angeles")


class LLMUnavailable(Exception):
    """Raised when no LLM answer can be obtained. `reason` is machine-readable for graceful degradation."""

    def __init__(self, reason: str, message: str = ""):
        self.reason = reason  # not_configured | budget_exceeded | quota_exhausted | rate_limited | timeout | error
        super().__init__(message or reason)


@dataclass
class LLMResponse:
    text: str | None
    parsed: BaseModel | None = None
    function_calls: list[dict] = field(default_factory=list)
    content: Any = None  # the model's Content object, for multi-turn tool loops
    usage: dict = field(default_factory=dict)
    model: str = ""


def pacific_day_start(now: datetime | None = None) -> datetime:
    now = (now or datetime.now(PACIFIC)).astimezone(PACIFIC)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def log_usage(**kw) -> None:
    try:
        with session_scope() as db:
            db.add(ApiUsageLog(**kw))
    except Exception as e:  # usage logging must never break a request
        log.warning("Could not write api_usage_log: %s", e)


def requests_today(kind: str, model: str | None = None) -> int:
    """Requests sent today (Pacific day). Google's quotas are per model, so count per model when given."""
    start = pacific_day_start()
    with session_scope() as db:
        return db.scalar(select(func.count(ApiUsageLog.id)).where(
            ApiUsageLog.created_at >= start, ApiUsageLog.request_kind == kind,
            *([ApiUsageLog.model == model] if model else []),
            ApiUsageLog.status.notin_(("budget_exceeded", "not_configured")))) or 0


class RateLimiter:
    def __init__(self, rpm: int, daily_budget: int, kind: str, max_concurrency: int = 1,
                 clock=time.monotonic, sleep=time.sleep, count_today=requests_today, model: str | None = None):
        self.rpm, self.daily_budget, self.kind, self.model = rpm, daily_budget, kind, model
        self._sem = threading.BoundedSemaphore(max(1, max_concurrency))
        self._window: deque[float] = deque()
        self._lock = threading.Lock()
        self._clock, self._sleep, self._count_today = clock, sleep, count_today

    def acquire(self) -> None:
        if self._count_today(self.kind, self.model) >= self.daily_budget:
            raise LLMUnavailable("budget_exceeded",
                                 f"Daily {self.kind} request budget ({self.daily_budget}) for {self.model} reached. "
                                 "Raise the budget in .env to match your AI Studio quota, or wait for the reset.")
        self._sem.acquire()
        try:
            while True:
                with self._lock:
                    now = self._clock()
                    while self._window and now - self._window[0] >= 60:
                        self._window.popleft()
                    if len(self._window) < self.rpm:
                        self._window.append(now)
                        return
                    wait = 60 - (now - self._window[0]) + 0.05
                log.info("RPM limit (%d/min) reached for %s; waiting %.1fs", self.rpm, self.kind, wait)
                self._sleep(wait)
        except BaseException:
            self._sem.release()
            raise

    def release(self) -> None:
        self._sem.release()


def _usage(resp) -> dict:
    um = getattr(resp, "usage_metadata", None)
    if um is None:
        return {}
    return {"input_tokens": getattr(um, "prompt_token_count", None),
            "output_tokens": getattr(um, "candidates_token_count", None),
            "thoughts_tokens": getattr(um, "thoughts_token_count", None),
            "total_tokens": getattr(um, "total_token_count", None)}


def _classify(e: Exception) -> tuple[str, bool, float | None]:
    """-> (status, retryable, server_hinted_delay_seconds)"""
    msg = str(e)
    hint = None
    m = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", msg)
    if m:
        hint = float(m.group(1))
    if isinstance(e, genai_errors.APIError):
        code = getattr(e, "code", None)
        if code == 429:
            if re.search(r"PerDay|per day|daily", msg, re.I):
                return "quota_exhausted", False, None
            return "rate_limited", True, hint
        if code == 404:
            return "model_unavailable", False, None
        if code in (500, 502, 503, 504):
            return "error", True, hint
        return "error", False, None
    name = type(e).__name__.lower()
    if "timeout" in name or "timed out" in msg.lower():
        return "timeout", True, None
    if "connect" in name:
        return "error", True, None
    return "error", False, None


class GeminiClient:
    def __init__(self, settings: Settings | None = None, sdk_client: Any = None, sleep=time.sleep):
        self.s = settings or get_settings()
        self.model = self.s.gemini_model
        self.embedding_model = self.s.gemini_embedding_model
        self._sleep = sleep
        self._model_errors: dict[str, str] = {}
        self._quota_exhausted_runs: set[str] = set()  # investigations that hit the provider's daily quota
        self._client = sdk_client
        if self._client is None and self.s.gemini_configured:
            self._client = genai.Client(
                api_key=self.s.gemini_api_key.get_secret_value(),
                http_options=types.HttpOptions(timeout=self.s.gemini_timeout_seconds * 1000))
        self.gen_limiter = RateLimiter(self.s.llm_requests_per_minute, self.s.llm_daily_request_budget, "generate",
                                       self.s.llm_max_concurrency, sleep=sleep, model=self.model)
        self.embed_limiter = RateLimiter(self.s.embedding_requests_per_minute,
                                         self.s.embedding_daily_request_budget, "embed", self.s.llm_max_concurrency,
                                         sleep=sleep, model=self.embedding_model)

    @property
    def available(self) -> bool:
        return self._client is not None

    # ------------------------------------------------------------------------------------- core
    def _call(self, kind: str, fn, *, agent: str | None, investigation_id: str | None, model: str):
        if self._client is None:
            raise LLMUnavailable("not_configured", "GEMINI_API_KEY is not set; LLM features are disabled.")
        if investigation_id and investigation_id in self._quota_exhausted_runs:
            # once the daily quota is hit, the rest of this investigation uses deterministic fallbacks
            raise LLMUnavailable("quota_exhausted", "Gemini daily quota was exhausted earlier in this investigation.")
        if model in self._model_errors:
            raise LLMUnavailable("model_unavailable", f"Model '{model}' previously returned 404 for this key: "
                                 f"{self._model_errors[model]}")
        limiter = self.gen_limiter if kind == "generate" else self.embed_limiter
        last: Exception | None = None
        for attempt in range(1, self.s.llm_max_retries + 2):
            try:
                limiter.acquire()
            except LLMUnavailable as e:
                log_usage(model=model, request_kind=kind, agent_name=agent, investigation_id=investigation_id,
                          attempt=attempt, status="budget_exceeded", error_type="budget_exceeded",
                          error_message=str(e))
                raise
            t0 = time.monotonic()
            try:
                resp = fn()
                ms = int((time.monotonic() - t0) * 1000)
                u = _usage(resp)
                log_usage(model=model, request_kind=kind, agent_name=agent, investigation_id=investigation_id,
                          attempt=attempt, status="success", latency_ms=ms, **u)
                return resp, u
            except _StructuredOutputError as e:
                ms = int((time.monotonic() - t0) * 1000)
                log_usage(model=model, request_kind=kind, agent_name=agent, investigation_id=investigation_id,
                          attempt=attempt, status="error", latency_ms=ms, error_type="invalid_structured_output",
                          error_message=str(e)[:2000], **e.usage)
                last, status, retryable, hint = e, "error", attempt == 1, None
            except Exception as e:
                ms = int((time.monotonic() - t0) * 1000)
                status, retryable, hint = _classify(e)
                log_usage(model=model, request_kind=kind, agent_name=agent, investigation_id=investigation_id,
                          attempt=attempt, status=status, latency_ms=ms, error_type=type(e).__name__,
                          error_message=str(e)[:2000])
                last = e
                if status == "quota_exhausted":
                    if investigation_id:
                        self._quota_exhausted_runs.add(investigation_id)
                    raise LLMUnavailable("quota_exhausted", "Gemini daily quota exhausted for this key.") from e
                if status == "model_unavailable":
                    self._model_errors[model] = str(e)[:500]  # stop spending requests on a missing model
                    raise LLMUnavailable("model_unavailable",
                                         f"Model '{model}' is not available to this API key; set a model your key "
                                         "can use (Settings shows the error).") from e
            finally:
                limiter.release()
            if not retryable or attempt > self.s.llm_max_retries:
                break
            delay = hint if hint is not None else self.s.llm_backoff_base_seconds * (2 ** (attempt - 1))
            delay = min(delay, 90) + random.uniform(0, 1)
            log.warning("LLM %s attempt %d failed (%s); retrying in %.1fs", kind, attempt, status, delay)
            self._sleep(delay)
        reason = status if status in ("rate_limited", "timeout") else "error"
        raise LLMUnavailable(reason, f"LLM request failed after retries: {last}") from last

    def generate(self, *, agent: str, system: str, contents: str | list, schema: type[BaseModel] | None = None,
                 tools: list[types.FunctionDeclaration] | None = None, investigation_id: str | None = None,
                 temperature: float | None = None, max_output_tokens: int | None = None,
                 tool_mode: str | None = None) -> LLMResponse:
        cfg: dict[str, Any] = dict(
            system_instruction=system,
            temperature=self.s.gemini_temperature if temperature is None else temperature,
            max_output_tokens=max_output_tokens or self.s.gemini_max_output_tokens,
        )
        # thinking_budget is a Gemini 2.5 control; newer models use thinking levels, so leave their default.
        if self.model.startswith("gemini-2.5"):
            if self.s.gemini_thinking_budget >= 0:
                cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=self.s.gemini_thinking_budget)
        elif self.s.gemini_thinking_level:
            cfg["thinking_config"] = types.ThinkingConfig(thinking_level=self.s.gemini_thinking_level.upper())
        if tools:
            cfg["tools"] = [types.Tool(function_declarations=tools)]
            cfg["automatic_function_calling"] = types.AutomaticFunctionCallingConfig(disable=True)
            if tool_mode:  # e.g. "NONE" forces a final text answer while keeping tool history valid
                cfg["tool_config"] = types.ToolConfig(
                    function_calling_config=types.FunctionCallingConfig(mode=tool_mode))
        if schema is not None and not tools:
            cfg["response_mime_type"] = "application/json"
            cfg["response_schema"] = schema
        config = types.GenerateContentConfig(**cfg)

        def do():
            resp = self._client.models.generate_content(model=self.model, contents=contents, config=config)
            parsed = None
            if schema is not None and not tools:
                try:
                    parsed = schema.model_validate_json(_strip_fences(resp.text or ""))
                except (ValidationError, ValueError) as e:
                    raise _StructuredOutputError(str(e), _usage(resp)) from e
            return _Wrapped(resp, parsed)

        wrapped, u = self._call("generate", do, agent=agent, investigation_id=investigation_id, model=self.model)
        resp = wrapped.resp
        calls = []
        for fc in getattr(resp, "function_calls", None) or []:
            calls.append({"name": fc.name, "args": dict(fc.args or {}), "id": getattr(fc, "id", None)})
        content = None
        cands = getattr(resp, "candidates", None)
        if cands:
            content = cands[0].content
        text = None
        if not calls:
            try:
                text = resp.text
            except Exception:
                text = None
        return LLMResponse(text=text, parsed=wrapped.parsed, function_calls=calls,
                           content=content, usage=u, model=self.model)

    def embed(self, texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT", agent: str | None = None,
              investigation_id: str | None = None) -> list[list[float]]:
        out: list[list[float]] = []
        bs = self.s.embedding_batch_size
        for i in range(0, len(texts), bs):
            batch = texts[i:i + bs]
            cfg = types.EmbedContentConfig(task_type=task_type, output_dimensionality=self.s.embedding_dim)

            def do(batch=batch, cfg=cfg):
                return self._client.models.embed_content(model=self.embedding_model, contents=batch, config=cfg)

            resp, _ = self._call("embed", do, agent=agent, investigation_id=investigation_id,
                                 model=self.embedding_model)
            out.extend([list(e.values) for e in resp.embeddings])
        return out


class _Wrapped:
    def __init__(self, resp, parsed):
        self.resp, self.parsed = resp, parsed
        self.usage_metadata = getattr(resp, "usage_metadata", None)


class _StructuredOutputError(Exception):
    def __init__(self, msg: str, usage: dict):
        super().__init__(msg)
        self.usage = usage


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    return t


_client_singleton: GeminiClient | None = None
_client_lock = threading.Lock()


def get_llm() -> GeminiClient:
    global _client_singleton
    with _client_lock:
        if _client_singleton is None:
            _client_singleton = GeminiClient()
        return _client_singleton


def set_llm(client: GeminiClient | None) -> None:
    """Tests inject a client backed by a fake SDK."""
    global _client_singleton
    with _client_lock:
        _client_singleton = client


def usage_summary(days: int = 14) -> dict:
    since = datetime.now(PACIFIC) - timedelta(days=days)
    with session_scope() as db:
        rows = db.scalars(select(ApiUsageLog).where(ApiUsageLog.created_at >= since)
                          .order_by(ApiUsageLog.created_at.desc())).all()
        recent = [{"id": r.id, "created_at": r.created_at.isoformat(), "model": r.model, "kind": r.request_kind,
                   "agent": r.agent_name, "investigation_id": r.investigation_id, "attempt": r.attempt,
                   "status": r.status, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
                   "thoughts_tokens": r.thoughts_tokens, "total_tokens": r.total_tokens,
                   "latency_ms": r.latency_ms, "error_type": r.error_type, "error_message": r.error_message}
                  for r in rows[:200]]
        by_day: dict[str, dict] = {}
        by_agent: dict[str, dict] = {}
        for r in rows:
            d = r.created_at.astimezone(PACIFIC).date().isoformat()
            for bucket, key in ((by_day, d), (by_agent, r.agent_name or "(none)")):
                b = bucket.setdefault(key, {"requests": 0, "input_tokens": 0, "output_tokens": 0, "errors": 0})
                b["requests"] += 1
                b["input_tokens"] += r.input_tokens or 0
                b["output_tokens"] += r.output_tokens or 0
                b["errors"] += 0 if r.status == "success" else 1
    s = get_settings()
    return {
        "model": s.gemini_model, "embedding_model": s.gemini_embedding_model, "configured": s.gemini_configured,
        "limits": {"requests_per_minute": s.llm_requests_per_minute, "daily_request_budget": s.llm_daily_request_budget,
                   "embedding_requests_per_minute": s.embedding_requests_per_minute,
                   "embedding_daily_request_budget": s.embedding_daily_request_budget,
                   "max_concurrency": s.llm_max_concurrency, "max_retries": s.llm_max_retries},
        "today": {"generate_requests": requests_today("generate", s.gemini_model),
                  "embed_requests": requests_today("embed", s.gemini_embedding_model),
                  "resets_at": (pacific_day_start() + timedelta(days=1)).isoformat()},
        "by_day": dict(sorted(by_day.items())), "by_agent": by_agent, "recent": recent,
    }
