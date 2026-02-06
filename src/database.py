"""
SQLAlchemy engine, session factory, and declarative Base.

Engine creation is deferred so that importing this module does not
immediately require a live database (needed for Alembic autogenerate).
"""

import logging

from sqlalchemy import create_engine, Engine
from sqlalchemy.orm import declarative_base, sessionmaker, Session

from src.config import DATABASE_URL

logger = logging.getLogger(__name__)

Base = declarative_base()

# Lazy-initialised singletons
_engine: Engine | None = None
_SessionLocal: sessionmaker | None = None


def get_engine() -> Engine:
    """Return the SQLAlchemy engine, creating it on first call."""
    global _engine
    if _engine is None:
        logger.info("[DB] Creating SQLAlchemy engine — url=%s", _mask_url(DATABASE_URL))
        _engine = create_engine(DATABASE_URL, pool_pre_ping=True)
        logger.info("[DB] Engine created successfully")
    return _engine


def get_session_factory() -> sessionmaker:
    """Return the session factory, creating it on first call."""
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            bind=get_engine(), autoflush=False, autocommit=False
        )
        logger.debug("[DB] Session factory initialised")
    return _SessionLocal


def get_db() -> Session:
    """Yield a database session (for FastAPI Depends)."""
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Run Alembic migrations to bring the database up to date."""
    from alembic.config import Config
    from alembic import command

    logger.info("[DB] Running Alembic migrations (upgrade head) ...")
    alembic_cfg = Config("alembic.ini")
    command.upgrade(alembic_cfg, "head")
    logger.info("[DB] Alembic migrations complete")


def _mask_url(url: str) -> str:
    """Mask password in a database URL for safe logging."""
    try:
        # postgresql://user:password@host:port/db  ->  postgresql://user:***@host:port/db
        if "@" in url and ":" in url.split("@")[0]:
            scheme_user, rest = url.rsplit("@", 1)
            pre_pass, _ = scheme_user.rsplit(":", 1)
            return f"{pre_pass}:***@{rest}"
    except Exception:
        pass
    return url
