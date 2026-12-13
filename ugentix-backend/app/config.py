"""Settings read from environment variables (and an optional .env file)."""
import os
from dataclasses import dataclass, field
from pathlib import Path


def _read_settings_file(path: Path) -> str:
    """The settings file as text, whatever Notepad saved it as.

    A person editing this file by hand on Windows can easily save it as UTF-16, or with a byte-order mark, and a
    plain UTF-8 read of that crashes the whole app before it starts. The file is theirs: read it, do not die on it.
    """
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _load_dotenv() -> None:
    path = Path(".env")
    if not path.exists():
        # Notepad likes to add .txt to a name it does not recognise: say so instead of silently starting without
        # the keys the reader just typed in.
        for candidate in (".env.txt", "env.txt"):
            if Path(candidate).exists():
                import sys as _sys
                print(f"UGENTIX: found {candidate} but the app reads .env - rename it to .env (no .txt).",
                      file=_sys.stderr)
                break
        return
    for line in _read_settings_file(path).replace("\ufeff", "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().strip('"').strip("'").lstrip("\ufeff")
        # A value pasted with a trailing space, wrapped in quotes, or followed by a comment is still that value.
        value = value.split(" #")[0].strip().strip('"').strip("'").strip()
        if key:
            os.environ.setdefault(key, value)


_load_dotenv()


def _bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _cors_origins() -> tuple[str, ...]:
    configured = os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return tuple(origin.strip() for origin in configured.split(",") if origin.strip())


def _cors_origin_regex() -> str | None:
    # Local development may use any port. An explicit deployment allowlist disables the regex.
    if "CORS_ORIGINS" in os.environ:
        return None
    return r"^http://(?:localhost|127\.0\.0\.1)(?::[0-9]+)?$"


@dataclass(frozen=True)
class Settings:
    database_url: str = os.environ.get("DATABASE_URL", "sqlite:///./ugentix.db")
    secret_key: str = os.environ.get("SECRET_KEY", "dev-only-secret-change-me")
    cors_origins: tuple = field(default_factory=_cors_origins)
    cors_origin_regex: str | None = field(default_factory=_cors_origin_regex)
    engine_mode: str = os.environ.get("ENGINE_MODE", "real")  # only "real": this build ships no demo engine
    allow_private_targets: bool = _bool("ALLOW_PRIVATE_TARGETS", False)
    expose_reset_token: bool = _bool("EXPOSE_RESET_TOKEN", False)
    max_active_simulations: int = int(os.environ.get("MAX_ACTIVE_SIMULATIONS", "2"))  # process-wide (one browser per run)
    max_active_simulations_per_user: int = int(os.environ.get("MAX_ACTIVE_SIMULATIONS_PER_USER", "5"))
    signup_invite_code: str = os.environ.get("SIGNUP_INVITE_CODE", "").strip()  # when set, signup requires this code
    # A deployment with one account: created from these on first start, with open signup closed. A public URL needs
    # this, or anyone who finds the address can create an account and point the crawler at their own site.
    admin_email: str = os.environ.get("UGENTIX_ADMIN_EMAIL", "").strip().lower()
    admin_password: str = os.environ.get("UGENTIX_ADMIN_PASSWORD", "")
    admin_name: str = os.environ.get("UGENTIX_ADMIN_NAME", "UGENTIX").strip() or "UGENTIX"
    access_token_hours: int = 24
    remember_me_days: int = 30
    reset_token_minutes: int = 30


settings = Settings()
