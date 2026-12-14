"""Request bodies (pydantic). Validation rules mirror the frontend's src/lib/validation.ts."""
import re
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator

AgentType = Literal["ExplorerAgent", "GoalOrientedAgent", "FrustratedAgent", "AccessibilityAgent"]
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")


def _email(v: str) -> str:
    v = v.strip().lower()
    if not _EMAIL_RE.match(v):
        raise ValueError("Enter a valid email address, like name@example.com.")
    return v


def _password(v: str) -> str:
    if len(v) < 8:
        raise ValueError("Use at least 8 characters.")
    if not re.search(r"[A-Za-z]", v) or not re.search(r"\d", v):
        raise ValueError("Include at least one letter and one number.")
    return v


def _url(v: str) -> str:
    v = v.strip()
    if not v or re.search(r"\s", v):
        raise ValueError("Enter a valid URL without spaces.")
    parsed = urlparse(v)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Start the URL with http:// or https://, for example https://example.com.")
    return v


class LoginRequest(BaseModel):
    email: str
    password: str = Field(min_length=1)
    remember_me: bool = False

    @field_validator("email")
    @classmethod
    def check_email(cls, v):
        return _email(v)


class SignupRequest(BaseModel):
    full_name: str
    email: str
    password: str
    terms_accepted: bool
    invite_code: str = ""

    @field_validator("email")
    @classmethod
    def check_email(cls, v):
        return _email(v)

    @field_validator("password")
    @classmethod
    def check_password(cls, v):
        return _password(v)

    @field_validator("full_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2 or len(v) > 120:
            raise ValueError("Your name must be between 2 and 120 characters.")
        return v

    @field_validator("terms_accepted")
    @classmethod
    def _terms(cls, v: bool) -> bool:
        if not v:
            raise ValueError("You must accept the terms.")
        return v


class ForgotPasswordRequest(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def check_email(cls, v):
        return _email(v)


class ResetPasswordRequest(BaseModel):
    reset_token: str = Field(min_length=1)
    new_password: str

    @field_validator("new_password")
    @classmethod
    def check_new_password(cls, v):
        return _password(v)


class ProfileUpdate(BaseModel):
    full_name: str
    email: str

    @field_validator("email")
    @classmethod
    def check_email(cls, v):
        return _email(v)

    @field_validator("full_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2 or len(v) > 120:
            raise ValueError("Your name must be between 2 and 120 characters.")
        return v


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str

    @field_validator("new_password")
    @classmethod
    def check_new_password(cls, v):
        return _password(v)


class NotificationPreferences(BaseModel):
    simulation_completed: bool
    simulation_failed: bool
    new_report_available: bool
    new_issue_detected: bool


class SettingsPayload(BaseModel):
    language: Literal["en", "ar"]
    notification_preferences: NotificationPreferences


class ApplicationDraft(BaseModel):
    application_name: str
    target_url: str
    description: str = ""

    @field_validator("target_url")
    @classmethod
    def check_target_url(cls, v):
        return _url(v)

    @field_validator("application_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2 or len(v) > 80:
            raise ValueError("The name must be between 2 and 80 characters.")
        return v

    @field_validator("description")
    @classmethod
    def _desc(cls, v: str) -> str:
        return v.strip()[:2000]


class AgentConfiguration(BaseModel):
    agent_id: str = Field(min_length=1, max_length=60)
    agent_type: AgentType
    agent_settings: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class NewTestConfiguration(BaseModel):
    """Test Configuration (INTERFACES.md 2.1) without test_id: the backend assigns it."""
    target_url: str
    selected_agents: list[AgentConfiguration] = Field(min_length=1, max_length=4)
    testing_goals: list[str] = Field(default_factory=list, max_length=20)
    simulation_settings: dict[str, Any] = Field(default_factory=dict)
    # On by default: a run that skips the market layer leaves whole sections with nothing to say, which reads as
    # broken rather than as a choice. It degrades honestly when no search provider is configured.
    market_research: bool = True
    market_query: str = Field(default="", max_length=300)

    @field_validator("target_url")
    @classmethod
    def check_target_url(cls, v):
        return _url(v)

    @field_validator("testing_goals")
    @classmethod
    def _goals(cls, v: list[str]) -> list[str]:
        return [g.strip() for g in v if g.strip()]


class NewTestRequest(BaseModel):
    application_id: str
    test_configuration: NewTestConfiguration


class QuickTestRequest(BaseModel):
    """The short form: a name and a URL. Everything else the engine needs, it decides itself."""

    application_name: str = Field(default="", max_length=80)
    target_url: str
    # Optional, collapsed under "Options" in the form: left empty, the engine's defaults apply.
    market_research: bool = True
    market_query: str = Field(default="", max_length=300)
    max_pages: int | None = Field(default=None, ge=1, le=20)
    time_budget_minutes: int | None = Field(default=None, ge=1, le=15)

    @field_validator("application_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        return v

    @field_validator("target_url")
    @classmethod
    def _url(cls, v):
        return _url(v)
