"""Settings from environment / .env. Nothing here opens a connection."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Real environment variables take precedence over .env.
load_dotenv(PROJECT_ROOT / ".env", override=False)


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class UiSettings:
    base_url: str
    username: str
    password: str
    headless: bool
    timeout_ms: int
    report_dir: Path

    @classmethod
    def from_env(cls) -> "UiSettings":
        report_dir = Path(_env("LOAM_REPORT_DIR", "reports"))
        if not report_dir.is_absolute():
            report_dir = PROJECT_ROOT / report_dir
        return cls(
            base_url=_env("LOAM_BASE_URL", "http://localhost:3000").rstrip("/"),
            username=_env("LOAM_USERNAME"),
            password=os.environ.get("LOAM_PASSWORD", ""),
            headless=_bool("LOAM_HEADLESS", True),
            timeout_ms=int(_env("LOAM_TIMEOUT_MS", "30000")),
            report_dir=report_dir,
        )


@dataclass(frozen=True)
class DbSettings:
    host: str
    port: int
    dbname: str
    user: str
    password: str
    sslmode: str
    school_id: int | None

    @classmethod
    def from_env(cls) -> "DbSettings":
        school = _env("LOAM_DB_SCHOOL_ID")
        return cls(
            host=_env("LOAM_DB_HOST"),
            port=int(_env("LOAM_DB_PORT", "5432") or 5432),
            dbname=_env("LOAM_DB_NAME"),
            user=_env("LOAM_DB_USER"),
            password=os.environ.get("LOAM_DB_PASSWORD", ""),
            sslmode=_env("LOAM_DB_SSLMODE", "prefer") or "prefer",
            school_id=int(school) if school else None,
        )

    def missing(self) -> list[str]:
        required = {
            "LOAM_DB_HOST": self.host,
            "LOAM_DB_NAME": self.dbname,
            "LOAM_DB_USER": self.user,
            "LOAM_DB_PASSWORD": self.password,
        }
        return [k for k, v in required.items() if not v]

    @property
    def is_configured(self) -> bool:
        return not self.missing()
