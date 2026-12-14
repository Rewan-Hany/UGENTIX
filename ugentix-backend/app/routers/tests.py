"""Tests router."""
import threading

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..deps import current_user
from ..errors import ApiError
from ..models import Application, Simulation, User, new_id
from ..schemas import NewTestRequest, QuickTestRequest
from ai_engine.security import UnsafeTarget, check_url
from ..services.data import get_app
from ..services.runner import start_simulation

router = APIRouter(prefix="/api/tests", tags=["tests"])
_SUBMIT_LOCK = threading.Lock()


def _active_count(db: Session, user: User | None = None) -> int:
    q = select(Simulation).where(Simulation.simulation_status.in_(("queued", "running")))
    if user is not None:
        q = q.where(Simulation.user_id == user.user_id)
    return len(list(db.scalars(q)))


def _require_browser() -> None:
    """A run is real or it does not happen: no browser here means the request is refused, not degraded."""
    from ai_engine.capabilities import capability_report

    report = capability_report()
    if report["can_run"]:
        return
    raise ApiError(409, "browser_missing", report["browser"]["message"],
                   {"install_commands": report["browser"]["install_commands"],
                    "reason": report["browser"]["reason"]})


def _start(db: Session, user: User, app: Application, config: dict) -> dict:
    """Creates the simulation row for a validated configuration and starts the run."""
    _require_browser()
    from ai_engine.llm.client import LLMConfig
    llm = LLMConfig.from_env()
    if llm.mode == "require" and not llm.ready:
        raise ApiError(409, "llm_missing", "Configure Gemini or the fallback provider before starting an AI run.")
    config = {**config, "fresh_run": True}
    test_id = new_id("test")
    enabled = [a for a in config["selected_agents"] if a.get("enabled", True)]
    with _SUBMIT_LOCK:
        own = _active_count(db, user)
        if own >= settings.max_active_simulations_per_user:
            raise ApiError(429, "too_many_simulations",
                           f"You already have {own} simulations running. Wait for one to finish.")
        total = _active_count(db)
        if total >= settings.max_active_simulations:
            raise ApiError(429, "server_busy",
                           "The simulator is at capacity right now (each run drives a real browser). Try again in a few minutes.")
        sim = Simulation(
            user_id=user.user_id, application_id=app.application_id, test_id=test_id, simulation_status="queued",
            engine_mode=settings.engine_mode, test_configuration=config,
            agent_run_status={a["agent_id"]: "waiting" for a in enabled},
        )
        db.add(sim)
        db.commit()
    start_simulation(sim.simulation_id)
    return {"submission_status": "accepted", "test_id": test_id, "simulation_id": sim.simulation_id,
            "application_id": app.application_id, "simulation_started": True, "engine": "browser",
            "message": "Simulation started: a real browser drives the target site."}


@router.post("", status_code=202)
def submit_test(body: NewTestRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Validates a Test Configuration (INTERFACES.md 2.1), assigns test_id, creates the simulation and starts it."""
    _require_browser()
    app = get_app(db, user, body.application_id)
    enabled = [a for a in body.test_configuration.selected_agents if a.enabled]
    if not enabled:
        raise ApiError(422, "validation_error", "Select at least one enabled agent.", {"fields": {"selected_agents": "Select at least one enabled agent."}})
    if len({a.agent_id for a in enabled}) != len(enabled):
        raise ApiError(422, "validation_error", "Agent ids must be unique.", {"fields": {"selected_agents": "Agent ids must be unique."}})

    if settings.engine_mode == "real":
        try:
            check_url(body.test_configuration.target_url, settings.allow_private_targets)
        except UnsafeTarget as e:
            raise ApiError(422, "validation_error", str(e), {"fields": {"target_url": str(e)}})
    return _start(db, user, app, body.test_configuration.model_dump())


#: The four simulated visitors every run uses. They are the engine's cast, not a user choice: the short form never
#: names them and the app UI never shows them.
DEFAULT_VISITORS = (
    ("agent_explorer", "ExplorerAgent"),
    ("agent_goal", "GoalOrientedAgent"),
    ("agent_frustrated", "FrustratedAgent"),
    ("agent_accessibility", "AccessibilityAgent"),
)


def derive_goals(target_url: str) -> list[str]:
    """Goals for a run the user did not describe: read the page and turn it into what a visitor would try to do.

    A page that cannot be read is not an error: the run then goes with two generic goals that fit any site.
    """
    generic = ["Explore the site's main pages and menus", "Reach the site's main action (sign up, contact or buy)"]
    try:
        import httpx
        from html import unescape
        import re as _re
        with httpx.Client(timeout=6.0, follow_redirects=False,
                          headers={"User-Agent": "UGENTIX/0.1 (usability check)"}) as client:
            page = client.get(target_url)
        if page.status_code >= 300:
            return generic
        title = _re.search(r"<title[^>]*>(.*?)</title>", page.text, _re.S | _re.I)
        heading = _re.search(r"<h1[^>]*>(.*?)</h1>", page.text, _re.S | _re.I)
        words = []
        for match in (heading, title):
            if match:
                text = unescape(_re.sub(r"<[^>]+>", " ", match.group(1)))
                text = " ".join(text.split())[:90]
                if text and text not in words:
                    words.append(text)
        if not words:
            return generic
        subject = words[0]
        return [f"Understand what {subject} offers and find the main pages",
                f"Reach the main action on {subject} (sign up, contact or buy)"]
    except Exception:
        return generic


@router.post("/quick", status_code=202)
def submit_quick_test(body: QuickTestRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Start a test from a name and a URL. The backend picks the visitors, the goals and every setting."""
    _require_browser()
    if settings.engine_mode == "real":
        try:
            check_url(body.target_url, settings.allow_private_targets)
        except UnsafeTarget as e:
            raise ApiError(422, "validation_error", str(e), {"fields": {"target_url": str(e)}})
    app = db.scalar(select(Application).where(Application.user_id == user.user_id,
                                              Application.target_url == body.target_url))
    if app is None:
        app = Application(user_id=user.user_id, application_name=body.application_name or (__import__("urllib.parse", fromlist=["urlsplit"]).urlsplit(body.target_url).hostname or "Product")[:80],
                          target_url=body.target_url, description="")
        db.add(app)
        db.commit()
    # Reserve model calls for all four visitors and the two report writers.
    decisions = min(8, max(2, body.time_budget_minutes or 5))
    config = {
        "target_url": body.target_url,
        "market_research": body.market_research,
        "market_query": body.market_query,
        "selected_agents": [{"agent_id": agent_id, "agent_type": agent_type, "agent_settings": {
                                "decision_budget": max(2, decisions // 2) if agent_id == "agent_goal" else decisions
                            }, "enabled": True}
                            for agent_id, agent_type in DEFAULT_VISITORS],
        "testing_goals": derive_goals(body.target_url),
        "simulation_settings": {k: v for k, v in (("max_pages", body.max_pages),
                                                 ("timeout_seconds", (body.time_budget_minutes or 0) * 60 or None))
                                if v is not None},
    }
    return _start(db, user, app, config)
