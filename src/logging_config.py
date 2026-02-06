"""
Centralised logging configuration for the Auto-Scheduling Bot.

Call ``setup_logging()`` once at application startup (before any other
module emits a log).  Every module should then just do::

    import logging
    logger = logging.getLogger(__name__)

Log levels
----------
- DEBUG   — detailed diagnostic info (token refreshes, SQL, message IDs)
- INFO    — high-level operational events (user connected, job started,
            email found, event created)
- WARNING — recoverable issues (no slots available, token refresh failed)
- ERROR   — failures that affect a single request / thread
- CRITICAL — application-level failures
"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
LOG_FILE = LOG_DIR / "auto_scheduling.log"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

# ── Formatters ───────────────────────────────────────────────────────────────

_CONSOLE_FMT = (
    "%(asctime)s │ %(levelname)-8s │ %(name)-28s │ %(message)s"
)
_FILE_FMT = (
    "%(asctime)s │ %(levelname)-8s │ %(name)s │ %(funcName)s:%(lineno)d │ %(message)s"
)
_DATE_FMT = "%Y-%m-%d %H:%M:%S"

_SETUP_DONE = False


def setup_logging() -> None:
    """Configure root logger with console + rotating file handlers."""
    global _SETUP_DONE
    if _SETUP_DONE:
        return
    _SETUP_DONE = True

    root = logging.getLogger()
    root.setLevel(LOG_LEVEL)

    # Clear any pre-existing handlers (e.g. from basicConfig or uvicorn)
    # so we get exactly the handlers we want.
    root.handlers.clear()

    # ── Console handler ───────────────────────────────────────────────
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(LOG_LEVEL)
    console.setFormatter(logging.Formatter(_CONSOLE_FMT, datefmt=_DATE_FMT))
    root.addHandler(console)

    # ── File handler (10 MB rotation, keep 5 backups) ─────────────────
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        LOG_FILE, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)  # always capture full detail to file
    file_handler.setFormatter(logging.Formatter(_FILE_FMT, datefmt=_DATE_FMT))
    root.addHandler(file_handler)

    # ── Quieten noisy third-party loggers ─────────────────────────────
    for noisy in (
        "httpx",
        "httpcore",
        "googleapiclient",
        "googleapiclient.discovery_cache",
        "google.auth",
        "urllib3",
        "apscheduler",
        "uvicorn.access",
        "alembic.runtime.plugins",
    ):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    root.info("Logging initialised  (level=%s, file=%s)", LOG_LEVEL, LOG_FILE)
