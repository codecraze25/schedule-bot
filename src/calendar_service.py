"""
Google Calendar API helpers — availability checking and event creation.
"""

import logging
import uuid
from datetime import datetime, timedelta, time as dt_time

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build, Resource

logger = logging.getLogger(__name__)


def get_calendar_service(creds: Credentials) -> Resource:
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


# ── Availability ─────────────────────────────────────────────────────────────

def get_busy_slots(
    service: Resource,
    calendar_id: str,
    time_min: datetime,
    time_max: datetime,
    timezone: str,
) -> list[dict]:
    """
    Query the Calendar FreeBusy API and return a list of
    ``{"start": datetime_str, "end": datetime_str}`` busy periods.
    """
    logger.debug(
        "[CALENDAR] Querying FreeBusy API — range=%s to %s, tz=%s",
        time_min.isoformat(), time_max.isoformat(), timezone,
    )
    body = {
        "timeMin": time_min.isoformat(),
        "timeMax": time_max.isoformat(),
        "timeZone": timezone,
        "items": [{"id": calendar_id}],
    }
    result = service.freebusy().query(body=body).execute()
    busy = result["calendars"].get(calendar_id, {}).get("busy", [])
    logger.debug("[CALENDAR] FreeBusy returned %d busy period(s)", len(busy))
    return busy


def find_available_slots(
    service: Resource,
    calendar_id: str = "primary",
    timezone: str = "America/New_York",
    duration_minutes: int = 30,
    num_slots: int = 5,
    working_start: int = 9,
    working_end: int = 17,
) -> list[dict]:
    """
    Return up to *num_slots* available time windows on the soonest weekdays
    within working hours (``working_start`` -- ``working_end``, inclusive of
    start, exclusive of end).

    Each slot is ``{"start": iso_str, "end": iso_str}``.
    """
    import zoneinfo

    tz = zoneinfo.ZoneInfo(timezone)
    now = datetime.now(tz)

    logger.info(
        "[CALENDAR] Searching for %d available %d-min slot(s) — "
        "tz=%s, hours=%d:00-%d:00, looking 14 days ahead",
        num_slots, duration_minutes, timezone, working_start, working_end,
    )

    # Look ahead up to 14 calendar days
    search_end = now + timedelta(days=14)

    busy = get_busy_slots(service, calendar_id, now, search_end, timezone)
    busy_ranges = [
        (
            datetime.fromisoformat(b["start"]),
            datetime.fromisoformat(b["end"]),
        )
        for b in busy
    ]
    logger.debug(
        "[CALENDAR] Found %d busy period(s) in the search window", len(busy_ranges),
    )

    slots: list[dict] = []
    current_day = now.date()

    while len(slots) < num_slots and current_day <= search_end.date():
        # Weekdays only (Mon=0 ... Fri=4)
        if current_day.weekday() < 5:
            slot_start_time = dt_time(working_start, 0)
            day_start = datetime.combine(current_day, slot_start_time, tzinfo=tz)

            # If today, skip past the current time
            if current_day == now.date():
                # Round up to next half-hour
                rounded = now.replace(second=0, microsecond=0)
                if rounded.minute % 30 != 0:
                    rounded += timedelta(minutes=30 - rounded.minute % 30)
                if rounded > day_start:
                    day_start = rounded

            day_end = datetime.combine(
                current_day, dt_time(working_end, 0), tzinfo=tz
            )

            candidate = day_start
            while candidate + timedelta(minutes=duration_minutes) <= day_end:
                cand_end = candidate + timedelta(minutes=duration_minutes)
                # Check overlap with busy ranges
                conflict = any(
                    not (cand_end <= bs or candidate >= be)
                    for bs, be in busy_ranges
                )
                if not conflict:
                    slots.append(
                        {
                            "start": candidate.isoformat(),
                            "end": cand_end.isoformat(),
                        }
                    )
                    if len(slots) >= num_slots:
                        break
                candidate += timedelta(minutes=30)

        current_day += timedelta(days=1)

    logger.info(
        "[CALENDAR] Slot search complete — found %d/%d requested slot(s)",
        len(slots), num_slots,
    )
    return slots


# ── Event creation ───────────────────────────────────────────────────────────

def create_event_with_meet(
    service: Resource,
    summary: str,
    start_iso: str,
    end_iso: str,
    timezone: str,
    attendees: list[str] | None = None,
    description: str = "",
) -> dict:
    """
    Create a calendar event **with a Google Meet link**.

    Returns the full event resource.
    """
    logger.info(
        "[CALENDAR] Creating event — summary=%r, start=%s, end=%s, "
        "attendees=%s",
        summary, start_iso, end_iso, attendees or [],
    )
    event_body: dict = {
        "summary": summary,
        "description": description,
        "start": {"dateTime": start_iso, "timeZone": timezone},
        "end": {"dateTime": end_iso, "timeZone": timezone},
        "conferenceData": {
            "createRequest": {
                "requestId": uuid.uuid4().hex,
                "conferenceSolutionKey": {"type": "hangoutsMeet"},
            }
        },
    }
    if attendees:
        event_body["attendees"] = [{"email": a} for a in attendees]

    created = (
        service.events()
        .insert(
            calendarId="primary",
            body=event_body,
            conferenceDataVersion=1,
        )
        .execute()
    )

    meet_link = (
        created.get("conferenceData", {})
        .get("entryPoints", [{}])[0]
        .get("uri", "N/A")
    )
    logger.info(
        "[CALENDAR] Event created successfully — event_id=%s, meet_link=%s, "
        "calendar_link=%s",
        created.get("id"),
        meet_link,
        created.get("htmlLink"),
    )
    return created
