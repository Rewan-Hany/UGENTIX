"""Database tables. Field names follow INTERFACES.md (snake_case)."""
import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base
from .timeutil import utcnow


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


DEFAULT_NOTIFICATION_PREFS = {
    "simulation_completed": True,
    "simulation_failed": True,
    "new_report_available": True,
    "new_issue_detected": True,
}


class User(Base):
    __tablename__ = "users"
    user_id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("user"))
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    profile_image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    language: Mapped[str] = mapped_column(String(5), default="en")
    notification_preferences: Mapped[dict] = mapped_column(JSON, default=lambda: dict(DEFAULT_NOTIFICATION_PREFS))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PasswordReset(Base):
    __tablename__ = "password_resets"
    reset_id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("reset"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class Application(Base):
    __tablename__ = "applications"
    application_id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("app"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), index=True)
    application_name: Mapped[str] = mapped_column(String(80))
    target_url: Mapped[str] = mapped_column(String(2048))
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Simulation(Base):
    """One simulation run. Journey steps, actions, metrics and feedback are stored as JSON documents."""
    __tablename__ = "simulations"
    simulation_id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("sim"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), index=True)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.application_id", ondelete="CASCADE"), index=True)
    test_id: Mapped[str] = mapped_column(String(40), index=True)
    simulation_status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|completed|failed
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    engine_mode: Mapped[str] = mapped_column(String(20), default="real")
    test_configuration: Mapped[dict] = mapped_column(JSON)
    agent_run_status: Mapped[dict] = mapped_column(JSON, default=dict)
    actions: Mapped[list] = mapped_column(JSON, default=list)
    journey_steps: Mapped[list] = mapped_column(JSON, default=list)
    performance_metrics: Mapped[list] = mapped_column(JSON, default=list)
    agent_feedback: Mapped[list] = mapped_column(JSON, default=list)
    report_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    issue_count: Mapped[int] = mapped_column(Integer, default=0)
    report_generated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # One row per cognitive step: the options the agent could see, the one it took, how its beliefs moved and
    # whether its persona gave up here. Written by the engine, read by the report and the comparison.
    agent_events: Mapped[list] = mapped_column(JSON, default=list)
    # The universal / persona_specific comparison for this run (same content as summary.persona_comparison).
    persona_comparison: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Issue(Base):
    __tablename__ = "issues"
    issue_id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("issue"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), index=True)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.application_id", ondelete="CASCADE"), index=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulations.simulation_id", ondelete="CASCADE"), index=True)
    issue_type: Mapped[str] = mapped_column(String(60))
    # The stable defect code and the values its sentence needs, so the screen can say it in either language.
    code: Mapped[str] = mapped_column(String(60), default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    recommendation: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    description: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(10))  # low|medium|high
    page_url: Mapped[str] = mapped_column(String(2048))
    related_agent: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Every agent that hit this defect, not only the one that reported it first.
    related_agents: Mapped[list] = mapped_column(JSON, default=list)
    detected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"
    notification_id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("notif"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), index=True)
    notification_type: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    link_to: Mapped[str] = mapped_column(String(200), default="")


class AnalysisArabic(Base):
    """The analysis written again in Arabic, kept so the copy is written once per run and not on every page load."""
    __tablename__ = "analysis_arabic"
    analysis_id: Mapped[str] = mapped_column(ForeignKey("simulations.simulation_id", ondelete="CASCADE"),
                                             primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="composed")  # model | composed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IssueArabic(Base):
    """One finding written again in Arabic: what happened, and what to change."""
    __tablename__ = "issue_arabic"
    issue_id: Mapped[str] = mapped_column(ForeignKey("issues.issue_id", ondelete="CASCADE"), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="composed")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
