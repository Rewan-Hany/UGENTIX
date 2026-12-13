import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .database import init_db
from .errors import register_error_handlers
from .routers import (account, analyses, analysis_arabic, applications, auth, capabilities, intelligence,
                       issue_arabic, market, reports, simulations, tests)
from .services.runner import recover_interrupted

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    n = recover_interrupted()
    if n:
        logging.getLogger("ugentix").warning("Marked %d interrupted simulation(s) as failed.", n)
    if settings.secret_key.startswith("dev-only") or settings.secret_key == "change-me-in-production":
        logging.getLogger("ugentix").warning("SECRET_KEY is the development default. Set a real one before deploying.")
    from .database import SessionLocal
    from .services.bootstrap import ensure_admin

    _db = SessionLocal()
    try:
        ensure_admin(_db)
    finally:
        _db.close()
    if settings.admin_email:
        logging.getLogger("ugentix").info("Single-account mode: %s. Open signup is closed.", settings.admin_email)
    yield


app = FastAPI(title="UGENTIX Backend", version="0.1.0", lifespan=lifespan,
              description="Backend for the UGENTIX frontend. Engine mode: %s." % settings.engine_mode)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
register_error_handlers(app)
for r in (auth.router, account.router, applications.router, tests.router, simulations.router, reports.router,
          market.router, intelligence.router, analyses.router, analysis_arabic.router,
          issue_arabic.router, capabilities.router):
    app.include_router(r)


@app.get("/api/health", tags=["meta"])
def health():
    """Liveness + readiness: 200 when the API can reach the database; 503 otherwise."""
    from fastapi.responses import JSONResponse
    from sqlalchemy import text
    from .database import SessionLocal
    db_ok = True
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db.close()
    except Exception:
        db_ok = False
    from ai_engine.capabilities import browser_available

    browser_ok = browser_available()
    payload = {"status": "ok" if (db_ok and browser_ok) else "degraded", "engine_mode": settings.engine_mode,
               "engine": "browser" if browser_ok else None, "browser_available": browser_ok,
               "database": "up" if db_ok else "down"}
    return JSONResponse(payload, status_code=200 if db_ok else 503)


@app.get("/api/engine/info", tags=["meta"])
def engine_info():
    """What the AI Engine will use: preferred provider, fallback, capabilities and health. Never a key."""
    from ai_engine.llm.client import LLMConfig
    from ai_engine.llm.manager import manager_from_env
    cfg = LLMConfig.from_env()
    snapshot = manager_from_env().snapshot()
    return {
        "engine_mode": settings.engine_mode,
        "allow_private_targets": settings.allow_private_targets,
        "llm": {"mode": "llm" if cfg.ready else "rule_based", "provider": cfg.provider, "model": cfg.model,
                "analysis_model": cfg.analysis_model or cfg.model, "reason": cfg.reason(),
                "max_calls": cfg.max_calls,
                "failover": {"enabled": bool(cfg.failover), "primary": snapshot["primary"],
                             "fallback": snapshot["fallback"], "active_provider": snapshot["active_provider"],
                             "active_model": snapshot["active_model"], "available": snapshot["available"],
                             "degraded": snapshot["degraded"],
                             "providers": [{k: p[k] for k in ("provider", "configured", "model", "capabilities",
                                                              "reason", "health") if k in p}
                                           for p in snapshot["providers"]],
                             "cost": snapshot["cost"]}},
    }


@app.get("/api/engine/providers", tags=["meta"])
def engine_providers():
    """Live provider health for the dashboard: state, cooldown, breaker count, tokens and cost per provider.

    Read-only and key-free: it reports whether a key is present, never its value.
    """
    from ai_engine.llm.manager import manager_from_env
    snapshot = manager_from_env().snapshot()
    return {
        "primary": snapshot["primary"], "fallback": snapshot["fallback"],
        "active_provider": snapshot["active_provider"], "active_model": snapshot["active_model"],
        "available": snapshot["available"], "degraded": snapshot["degraded"],
        "switches": snapshot["switches"], "recoveries": snapshot["recoveries"], "retries": snapshot["retries"],
        "exhausted_calls": snapshot["exhausted_calls"],
        "providers": snapshot["providers"], "events": snapshot["events"],
        "settings": snapshot["settings"], "cost": snapshot["cost"], "policy": snapshot["policy"],
    }


@app.post("/api/engine/providers/reset", status_code=204, tags=["meta"])
def engine_providers_reset():
    """Close every open circuit and clear the event log, so a recovered provider is used immediately again."""
    from ai_engine.llm.manager import shared_registry
    shared_registry().reset()
    return Response(status_code=204)


# Single-container deployments (e.g. Hugging Face Spaces, portable Windows exe): serve the built
# frontend from the same process. In the compose setup nginx serves the SPA instead and this mount
# simply does not exist. Registered LAST so the catch-all never shadows /api/* routes.
import os as _os
from pathlib import Path as _Path
_frontend_dist = _Path(_os.environ.get("FRONTEND_DIST", "frontend_dist"))
if (_frontend_dist / "index.html").is_file():
    from fastapi.responses import FileResponse

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        file = _frontend_dist / path if path and (_frontend_dist / path).is_file() else _frontend_dist / "index.html"
        return FileResponse(file)
else:
    logging.getLogger("ugentix").warning(
        "No built frontend at %s (index.html missing) - serving API only. The web app will answer 404.",
        _frontend_dist,
    )
