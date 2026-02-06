"""
SQLAlchemy ORM models.
"""

from datetime import datetime

from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    DateTime,
    JSON,
    ForeignKey,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import relationship

from src.database import Base


class Connection(Base):
    """A connected Google account."""

    __tablename__ = "connections"

    id = Column(Integer, primary_key=True)
    email = Column(String(320), unique=True, nullable=False)
    display_name = Column(String(255), default="")
    access_token = Column(Text, nullable=False)
    refresh_token = Column(Text, nullable=False)
    token_expiry = Column(DateTime, nullable=True)
    scopes = Column(Text, default="")
    timezone = Column(String(64), default="America/New_York")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    last_checked_at = Column(DateTime, nullable=True)

    threads = relationship(
        "ProcessedThread", back_populates="connection", cascade="all, delete-orphan"
    )


class ProcessedThread(Base):
    """Tracks each Gmail thread we have acted on."""

    __tablename__ = "processed_threads"

    id = Column(Integer, primary_key=True)
    connection_id = Column(Integer, ForeignKey("connections.id"), nullable=False)
    thread_id = Column(String(64), nullable=False)
    subject = Column(String(998), default="")
    status = Column(String(32), default="pending")
    # ↑ pending | slots_proposed | event_created | ignored
    requester_email = Column(String(320), default="")
    requester_name = Column(String(255), default="")
    meeting_duration_minutes = Column(Integer, default=30)
    proposed_slots = Column(JSON, nullable=True)
    confirmed_slot = Column(DateTime, nullable=True)
    calendar_event_id = Column(String(255), nullable=True)
    last_message_id = Column(String(64), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    connection = relationship("Connection", back_populates="threads")

    __table_args__ = (
        UniqueConstraint("connection_id", "thread_id", name="uq_conn_thread"),
    )
