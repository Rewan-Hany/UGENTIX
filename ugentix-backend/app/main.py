import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .database import init_db
from .errors import ApiError, register_error_handlers
from .routers import (account, analyses, analysis_arabic, applications, auth, capabilities, intelligence,
                       issue_arabic, market, reports, simulations, tests)
from .services.runner import recover_interrupted

PUBLIC = os.getenv("UGENTIX_PUBLIC") == "1"


def _require_local_settings():
    if PUBLIC:
        raise HTTPException(status_code=403, detail="Provider configuration is managed by the host.")


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if PUBLIC and (settings.secret_key.startswith("dev-only") or len(settings.secret_key) < 32
                   or settings.allow_private_targets or settings.expose_reset_token):
        raise RuntimeError("Invalid public deployment settings")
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
        "providers": snapshot["providers"], "events": [] if PUBLIC else snapshot["events"],
        "settings": snapshot["settings"], "cost": snapshot["cost"], "policy": snapshot["policy"],
    }


@app.post("/api/engine/providers/reset", status_code=204, tags=["meta"])
def engine_providers_reset():
    """Close every open circuit and clear the event log, so a recovered provider is used immediately again."""
    _require_local_settings()
    from ai_engine.llm.manager import shared_registry
    shared_registry().reset()
    return Response(status_code=204)


# --- keys from inside the app -------------------------------------------------------------------------------
# The settings file is written by this endpoint, in the one form the app can always read: UTF-8, no byte-order
# mark, one KEY=value per line. Nobody has to open a text editor, and no encoding can break the app again.
_KEY_NAMES = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY", "tavily": "TAVILY_API_KEY"}
_KEY_NAMES.update({name + "_2": var + "_2" for name, var in _KEY_NAMES.items()})
_ENV_PATH = Path(".env")


def _read_env_lines() -> list[str]:
    from .config import _read_settings_file
    if not _ENV_PATH.exists():
        return []
    return _read_settings_file(_ENV_PATH).replace("\ufeff", "").splitlines()


def _mask(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    return f"…{value[-4:]}" if len(value) > 8 else "…"


@app.get("/api/engine/keys", tags=["meta"])
def engine_keys():
    """Which keys this installation has, without ever returning a key value."""
    from ai_engine.market.client import MarketIntelligence
    from ai_engine.llm.manager import manager_from_env

    manager = manager_from_env()
    snapshot = manager.snapshot()
    rows = []
    for name, env_name in _KEY_NAMES.items():
        value = (os.environ.get(env_name) or "").strip()
        rows.append({"provider": name, "env": env_name, "present": bool(value), "tail": "" if PUBLIC else _mask(value)})
    providers = {p.get("provider"): p for p in snapshot["providers"]}
    for row in rows:
        entry = providers.get(row["provider"]) or {}
        health = entry.get("health") or {}
        row["state"] = health.get("state")
        row["configured"] = entry.get("configured")
        row["model"] = entry.get("model")
    market = None
    try:
        client = MarketIntelligence()
        try:
            market = client.capabilities().search_available
        finally:
            client.close()
    except Exception:  # noqa: BLE001 - the key screen must not fail because the market layer is unhappy
        market = None
    from ai_engine.llm.writer import writer_status
    return {"keys": rows, "writer": writer_status(), "search_available": market, "active_provider": snapshot["active_provider"],
            "available": snapshot["available"], "file": "" if PUBLIC else str(_ENV_PATH.resolve())}


@app.post("/api/engine/keys", tags=["meta"])
def engine_keys_save(payload: dict):
    """Write the keys the reader pasted, in the app's own format, and use them at once without a restart."""
    _require_local_settings()
    # Keys are opaque tokens. Ignore paste formatting and leave blank fields unchanged.
    # The routers already skip identical keys, so duplicates must not block other providers.
    wanted = {}
    for name, raw in (payload or {}).items():
        if name not in _KEY_NAMES or not isinstance(raw, str):
            continue
        value = raw.strip().removeprefix(_KEY_NAMES[name] + "=").strip().strip("\"'")
        value = "".join(value.split()).replace("\ufeff", "").replace("\u200b", "")
        if value and (not value.isascii() or not value.isprintable() or ":" in value or
                      any(c in value for c in ('"', "'", "#", ","))):
            raise ApiError(400, "key_paste", "Paste only the key, with no labels or trailing text.", {"field": name})
        if value:
            wanted[name] = value
    lines = _read_env_lines()
    replacing = {_KEY_NAMES[name] for name in wanted}
    kept: list[str] = []
    for line in lines:
        key = line.split("=", 1)[0].strip()
        if key in replacing:
            continue                       # replaced below, so a key is never written twice
        kept.append(line)                  # every other key stays exactly as it was
    for name, value in wanted.items():
        kept.append(f"{_KEY_NAMES[name]}={value}")
    if not _ENV_PATH.exists():
        example = Path(".env.example")
        if example.exists():
            from .config import _read_settings_file
            kept = [ln for ln in _read_settings_file(example).splitlines()
                    if ln.split("=", 1)[0].strip() not in _KEY_NAMES.values()] + kept
    _ENV_PATH.write_text("\n".join(kept).rstrip("\n") + "\n", encoding="utf-8", newline="\n")
    try:
        os.chmod(_ENV_PATH, 0o600)
    except OSError:
        pass
    os.environ.update({_KEY_NAMES[name]: value for name, value in wanted.items()})
    # A new key means a new provider configuration: the health registry is rebuilt so the next call sees it.
    from ai_engine.llm.manager import shared_registry
    shared_registry().reset()
    return engine_keys()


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
        root = _frontend_dist.resolve()
        candidate = (root / path).resolve()
        if not candidate.is_relative_to(root):
            raise HTTPException(status_code=404)
        file = candidate if candidate.is_file() else root / "index.html"
        return FileResponse(file)
else:
    logging.getLogger("ugentix").warning(
        "No built frontend at %s (index.html missing) - serving API only. The web app will answer 404.",
        _frontend_dist,
    )
