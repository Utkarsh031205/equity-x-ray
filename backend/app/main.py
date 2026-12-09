"""EquityX-Ray API."""
from __future__ import annotations

import hmac
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import analysis, companies, documents, investigations, workspace
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger

configure_logging()
log = get_logger("equityxray")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.agents.runner import checkpointer, mark_interrupted_on_startup
    from app.database.init_db import init_db

    init_db()
    with checkpointer():
        pass  # creates LangGraph checkpoint tables once
    n = mark_interrupted_on_startup()
    if n:
        log.warning("%d investigation(s) were interrupted by a restart; they can be resumed.", n)
    s = get_settings()
    log.info("EquityX-Ray API ready (model=%s, gemini_configured=%s)", s.gemini_model, s.gemini_configured)
    yield


app = FastAPI(title="EquityX-Ray API", version="0.1.0", lifespan=lifespan)
settings = get_settings()
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

_hits: dict[str, deque] = defaultdict(deque)


@app.middleware("http")
async def guard(request: Request, call_next):
    s = get_settings()
    if request.url.path.startswith("/api") and request.url.path != "/api/health":
        if s.api_access_token:
            supplied = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
            if not hmac.compare_digest(supplied, s.api_access_token.get_secret_value()):
                return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        key = request.client.host if request.client else "?"  # not X-Forwarded-For: clients could spoof it
        q, now = _hits[key], time.monotonic()
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= s.api_rate_limit_per_minute:
            return JSONResponse({"detail": "Rate limit exceeded; slow down."}, status_code=429,
                                headers={"Retry-After": "30"})
        q.append(now)
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > (s.max_upload_mb + 1) * 1024 * 1024:
            return JSONResponse({"detail": f"Request exceeds the {s.max_upload_mb} MB limit."}, status_code=413)
    return await call_next(request)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Internal server error. See server logs for details."}, status_code=500)


@app.get("/api/health")
def health():
    s = get_settings()
    return {"status": "ok", "model": s.gemini_model, "gemini_configured": s.gemini_configured}


for r in (workspace.router, companies.router, analysis.router, documents.router, investigations.router):
    app.include_router(r)
