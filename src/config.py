"""
Centralised configuration loaded from environment / .env file.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ── Google OAuth ─────────────────────────────────────────────────────────────
GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET: str = os.getenv("GOOGLE_CLIENT_SECRET", "")

SCOPES: list[str] = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
]

# ── OpenAI / Agno ───────────────────────────────────────────────────────────
OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")

# ── PostgreSQL ───────────────────────────────────────────────────────────────
_raw_db_url: str = os.getenv(
    "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/auto_scheduling"
)
# SQLAlchemy 2.x requires "postgresql://" — fix the legacy "postgres://" scheme
# that some providers (e.g. Heroku) still use.
DATABASE_URL: str = (
    _raw_db_url.replace("postgres://", "postgresql://", 1)
    if _raw_db_url.startswith("postgres://")
    else _raw_db_url
)

# ── App / Server ─────────────────────────────────────────────────────────────
APP_HOST: str = os.getenv("APP_HOST", "0.0.0.0")
APP_PORT: int = int(os.getenv("APP_PORT", "8080"))
BASE_URL: str = os.getenv("BASE_URL", "http://localhost:8080")

REDIRECT_URI: str = f"{BASE_URL}/auth/google-callback"

# ── Scheduler ────────────────────────────────────────────────────────────────
CRON_INTERVAL_MINUTES: int = int(os.getenv("CRON_INTERVAL_MINUTES", "1"))
