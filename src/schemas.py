"""
Pydantic schemas used by the Agno LLM agent for structured output
and by FastAPI for request / response validation.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


# ── LLM structured output ───────────────────────────────────────────────────

class EmailThreadAnalysis(BaseModel):
    """Structured result returned by the Agno agent after analysing an email thread."""

    action: Literal[
        "propose_slots",
        "confirm_and_create",
        "no_action",
    ] = Field(
        description=(
            "'propose_slots'  — someone is requesting a meeting/call and we need to propose time slots. "
            "'confirm_and_create' — a timeslot has been confirmed by the requester and we should create the calendar event. "
            "'no_action' — the thread does not require any scheduling action."
        )
    )
    summary: str = Field(description="One-sentence summary of the thread state")
    requester_name: str = Field(default="", description="Name of the person requesting the meeting")
    requester_email: str = Field(default="", description="Email address of the requester")
    meeting_title: str = Field(default="Meeting", description="Short title for the calendar event")
    meeting_duration_minutes: int = Field(default=30, description="Duration in minutes")
    confirmed_datetime_iso: Optional[str] = Field(
        default=None,
        description="ISO-8601 datetime of the confirmed slot (only when action is confirm_and_create)",
    )
    date_preferences: str = Field(
        default="",
        description="Any date/time preferences mentioned by the requester (free text)",
    )


# ── API response schemas ────────────────────────────────────────────────────

class ConnectionOut(BaseModel):
    id: int
    email: str
    display_name: str
    timezone: str
    created_at: datetime
    last_checked_at: Optional[datetime]

    class Config:
        from_attributes = True
