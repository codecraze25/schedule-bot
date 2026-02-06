"""
Background scheduler — runs a per-connection cron job that:
  1. Fetches new *unread* emails
  2. Groups them by thread and checks against last_message_id
  3. Analyses new threads with the LLM
  4. Proposes timeslots or creates calendar events as needed
"""

import logging
import time
from datetime import datetime, timezone, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from src.config import CRON_INTERVAL_MINUTES
from src.database import get_session_factory
from src.models import Connection, ProcessedThread
from src.gmail import (
    build_credentials,
    refresh_if_needed,
    get_gmail_service,
    list_unread_messages,
    get_thread,
    parse_message,
    format_thread_for_llm,
    send_reply,
    mark_thread_read,
)
from src.calendar_service import (
    get_calendar_service,
    find_available_slots,
    create_event_with_meet,
)
from src.agent import analyse_thread

logger = logging.getLogger(__name__)

# Single global scheduler instance
_scheduler = BackgroundScheduler(daemon=True)


def get_scheduler() -> BackgroundScheduler:
    return _scheduler


# ── Job logic ────────────────────────────────────────────────────────────────

def _process_connection(connection_id: int) -> None:  # noqa: C901
    """One full pass for a single connected account."""
    job_start = time.perf_counter()
    db = get_session_factory()()
    try:
        conn: Connection | None = db.get(Connection, connection_id)
        if conn is None:
            logger.warning(
                "[JOB] Connection id=%s no longer exists — skipping job",
                connection_id,
            )
            return

        logger.info(
            "[JOB] ---- Starting scan for user: %s (connection_id=%s) ----",
            conn.email, conn.id,
        )

        # ── 1. Build & refresh credentials ───────────────────────────────
        creds = build_credentials(conn.access_token, conn.refresh_token, conn.token_expiry)
        if refresh_if_needed(creds):
            conn.access_token = creds.token
            conn.token_expiry = creds.expiry
            db.commit()

        gmail = get_gmail_service(creds)
        calendar = get_calendar_service(creds)

        # ── 2. Fetch unread messages ─────────────────────────────────────
        raw_messages = list_unread_messages(gmail, max_results=50)

        if not raw_messages:
            logger.info(
                "[JOB] No unread emails for %s — nothing to do", conn.email,
            )
            conn.last_checked_at = datetime.now(timezone.utc)
            db.commit()
            elapsed = time.perf_counter() - job_start
            logger.info(
                "[JOB] ---- Scan complete for %s (%.1fs, 0 emails) ----",
                conn.email, elapsed,
            )
            return

        # ── 3. Group by thread, keeping the newest email per thread ──────
        # messages.list returns newest first, so the first occurrence of a
        # threadId is the latest email in that thread.
        #
        # If the requester sent multiple emails in the same thread before
        # this scan, they all share the same threadId.  We only need to
        # track the *newest* email_id because get_thread() always fetches
        # the complete thread (every message) regardless — the LLM will
        # see all of them.  Storing the newest id ensures we won't
        # re-process the thread until an even newer email arrives.
        thread_to_email: dict[str, str] = {}
        for msg in raw_messages:
            tid = msg["threadId"]
            if tid not in thread_to_email:
                thread_to_email[tid] = msg["id"]

        logger.info(
            "[JOB] %d unread email(s) across %d thread(s) for %s",
            len(raw_messages), len(thread_to_email), conn.email,
        )

        # ── 4. Filter: only process threads with a new email ─────────────
        processed_count = 0
        skipped_count = 0
        error_count = 0

        for thread_id, latest_msg_id in thread_to_email.items():
            pt = (
                db.query(ProcessedThread)
                .filter_by(connection_id=conn.id, thread_id=thread_id)
                .first()
            )

            # If we already processed this exact email, skip
            if pt and pt.last_message_id == latest_msg_id:
                logger.debug(
                    "[JOB] thread_id=%s — last_message_id unchanged (%s), skipping",
                    thread_id, latest_msg_id,
                )
                skipped_count += 1
                continue

            logger.info(
                "[JOB] thread_id=%s — new email detected (email_id=%s, "
                "previous=%s) — will process",
                thread_id,
                latest_msg_id,
                pt.last_message_id if pt else "(none)",
            )

            try:
                _handle_thread(db, conn, gmail, calendar, thread_id, latest_msg_id)
                processed_count += 1
            except Exception:
                error_count += 1
                logger.exception(
                    "[JOB] Error processing thread_id=%s for %s",
                    thread_id, conn.email,
                )

        conn.last_checked_at = datetime.now(timezone.utc)
        db.commit()

        elapsed = time.perf_counter() - job_start
        logger.info(
            "[JOB] ---- Scan complete for %s (%.1fs, %d processed, "
            "%d skipped, %d errors) ----",
            conn.email, elapsed, processed_count, skipped_count, error_count,
        )

    finally:
        db.close()


def _handle_thread(
    db,
    conn: Connection,
    gmail,
    calendar,
    thread_id: str,
    latest_msg_id: str,
) -> None:
    """Analyse one thread and take action."""
    logger.info(
        "[THREAD] Processing thread_id=%s for %s (triggered by email_id=%s)",
        thread_id, conn.email, latest_msg_id,
    )
    full = get_thread(gmail, thread_id)
    raw_msgs = full.get("messages", [])
    if not raw_msgs:
        logger.debug("[THREAD] Thread %s has no messages — skipping", thread_id)
        return

    messages = [parse_message(m) for m in raw_msgs]
    latest_msg = messages[-1]
    subject = messages[0].get("subject", "Meeting")

    logger.info(
        "[THREAD] thread_id=%s — subject=%r, %d message(s), latest from=%s",
        thread_id, subject, len(messages), latest_msg["from"],
    )

    # Look up existing record
    pt = (
        db.query(ProcessedThread)
        .filter_by(connection_id=conn.id, thread_id=thread_id)
        .first()
    )

    # Skip if the latest message is from us (our own auto-reply)
    if conn.email.lower() in latest_msg["from"].lower():
        if pt and pt.status == "slots_proposed":
            logger.debug(
                "[THREAD] thread_id=%s — latest message is our own reply, "
                "still waiting for confirmation — updating last_message_id",
                thread_id,
            )
            pt.last_message_id = latest_msg_id
            db.commit()
            return
        if not pt:
            logger.debug(
                "[THREAD] thread_id=%s — latest message is from us, "
                "no record — skipping",
                thread_id,
            )
            return

    # Skip if already fully handled (event created / ignored)
    if pt and pt.status == "event_created":
        logger.debug(
            "[THREAD] thread_id=%s — already handled (status=%s) — "
            "updating last_message_id",
            thread_id, pt.status,
        )
        pt.last_message_id = latest_msg_id
        db.commit()
        return

    # ── Analyse with LLM ─────────────────────────────────────────────
    thread_text = format_thread_for_llm(messages)
    analysis = analyse_thread(
        thread_text=thread_text,
        user_name=conn.display_name or conn.email,
        user_email=conn.email,
        timezone=conn.timezone,
    )

    # ── Act on analysis ──────────────────────────────────────────────
    if analysis.action == "no_action":
        logger.info(
            "[THREAD] thread_id=%s — LLM decided no_action: %s",
            thread_id, analysis.summary,
        )
        if not pt:
            pt = ProcessedThread(
                connection_id=conn.id,
                thread_id=thread_id,
                subject=subject,
                status="ignored",
                last_message_id=latest_msg_id,
            )
            db.add(pt)
        else:
            pt.status = "ignored"
            pt.last_message_id = latest_msg_id
        db.commit()
        return

    if analysis.action == "propose_slots":
        logger.info(
            "[THREAD] thread_id=%s — LLM decided propose_slots "
            "(requester=%s, duration=%d min)",
            thread_id,
            analysis.requester_email or "(unknown)",
            analysis.meeting_duration_minutes or 30,
        )
        _do_propose_slots(
            db, conn, gmail, calendar, thread_id,
            messages, analysis, pt, latest_msg_id,
        )

    elif analysis.action == "confirm_and_create":
        logger.info(
            "[THREAD] thread_id=%s — LLM decided confirm_and_create "
            "(confirmed=%s, requester=%s)",
            thread_id,
            analysis.confirmed_datetime_iso,
            analysis.requester_email or "(unknown)",
        )
        _do_confirm_and_create(
            db, conn, gmail, calendar, thread_id,
            messages, analysis, pt, latest_msg_id,
        )


def _do_propose_slots(
    db, conn, gmail, calendar, thread_id, messages, analysis, pt, latest_msg_id,
):
    """Find available slots and reply with them."""
    duration = analysis.meeting_duration_minutes or 30

    logger.info(
        "[SLOTS] Finding available %d-min slots for %s (tz=%s) ...",
        duration, conn.email, conn.timezone,
    )
    slots = find_available_slots(
        service=calendar,
        calendar_id="primary",
        timezone=conn.timezone,
        duration_minutes=duration,
        num_slots=5,
    )

    if not slots:
        logger.warning(
            "[SLOTS] No available slots found for %s in the next 14 days",
            conn.email,
        )
        return

    logger.info("[SLOTS] Found %d available slot(s) for %s", len(slots), conn.email)

    # Format reply
    user_name = conn.display_name or conn.email
    lines = [f"Hi {analysis.requester_name or 'there'},\n"]
    lines.append(
        f"{user_name} is available at the following times "
        f"({conn.timezone}):\n"
    )
    import zoneinfo

    tz = zoneinfo.ZoneInfo(conn.timezone)
    for i, s in enumerate(slots, 1):
        start_dt = datetime.fromisoformat(s["start"]).astimezone(tz)
        end_dt = datetime.fromisoformat(s["end"]).astimezone(tz)
        lines.append(
            f"  {i}. {start_dt.strftime('%A, %B %d, %Y  %I:%M %p')} – "
            f"{end_dt.strftime('%I:%M %p')}"
        )

    lines.append(
        f"\nPlease reply with the slot number or time that works best for you."
    )
    lines.append(f"\nBest regards,\n{user_name}")
    body = "\n".join(lines)

    latest = messages[-1]
    subject = messages[0].get("subject", "Meeting")
    send_reply(
        service=gmail,
        thread_id=thread_id,
        original_message_id=latest["message_id"],
        to=analysis.requester_email or latest["from"],
        subject=subject,
        body_text=body,
    )

    # Upsert DB record
    slot_data = slots
    if not pt:
        pt = ProcessedThread(
            connection_id=conn.id,
            thread_id=thread_id,
            subject=subject,
            status="slots_proposed",
            requester_email=analysis.requester_email,
            requester_name=analysis.requester_name,
            meeting_duration_minutes=duration,
            proposed_slots=slot_data,
            last_message_id=latest_msg_id,
        )
        db.add(pt)
    else:
        pt.status = "slots_proposed"
        pt.proposed_slots = slot_data
        pt.last_message_id = latest_msg_id
        pt.requester_email = analysis.requester_email or pt.requester_email
        pt.requester_name = analysis.requester_name or pt.requester_name

    mark_thread_read(gmail, thread_id)
    db.commit()
    logger.info(
        "[SLOTS] Proposed %d slot(s) for thread_id=%s — reply sent to %s",
        len(slots), thread_id, analysis.requester_email or latest["from"],
    )


def _do_confirm_and_create(
    db, conn, gmail, calendar, thread_id, messages, analysis, pt, latest_msg_id,
):
    """Verify the confirmed slot is available, then create the event."""
    confirmed_iso = analysis.confirmed_datetime_iso
    if not confirmed_iso:
        logger.warning(
            "[EVENT] confirm_and_create but no confirmed_datetime_iso "
            "for thread_id=%s — falling back to re-proposing slots",
            thread_id,
        )
        _do_propose_slots(
            db, conn, gmail, calendar, thread_id,
            messages, analysis, pt, latest_msg_id,
        )
        return

    confirmed_start = datetime.fromisoformat(confirmed_iso)
    duration = (
        (pt.meeting_duration_minutes if pt else None)
        or analysis.meeting_duration_minutes
        or 30
    )
    confirmed_end = confirmed_start + timedelta(minutes=duration)

    logger.info(
        "[EVENT] Verifying availability for %s — %s to %s",
        conn.email, confirmed_start.isoformat(), confirmed_end.isoformat(),
    )

    # Double-check availability
    from src.calendar_service import get_busy_slots

    busy = get_busy_slots(
        calendar, "primary", confirmed_start, confirmed_end, conn.timezone
    )
    if busy:
        logger.warning(
            "[EVENT] Confirmed slot is no longer available for %s — "
            "re-proposing new slots (busy periods=%d)",
            conn.email, len(busy),
        )
        _do_propose_slots(
            db, conn, gmail, calendar, thread_id,
            messages, analysis, pt, latest_msg_id,
        )
        return

    # Create event with Google Meet
    user_name = conn.display_name or conn.email
    subject = messages[0].get("subject", "Meeting")
    meeting_title = analysis.meeting_title or subject

    attendees = [conn.email]
    if analysis.requester_email:
        attendees.append(analysis.requester_email)

    logger.info(
        "[EVENT] Creating calendar event — title=%r, start=%s, "
        "duration=%d min, attendees=%s",
        meeting_title, confirmed_start.isoformat(), duration, attendees,
    )
    event = create_event_with_meet(
        service=calendar,
        summary=meeting_title,
        start_iso=confirmed_start.isoformat(),
        end_iso=confirmed_end.isoformat(),
        timezone=conn.timezone,
        attendees=attendees,
        description=f"Auto-scheduled from Gmail thread {thread_id}.",
    )

    # Send confirmation reply
    meet_link = (
        event.get("conferenceData", {})
        .get("entryPoints", [{}])[0]
        .get("uri", "")
    )
    import zoneinfo

    tz = zoneinfo.ZoneInfo(conn.timezone)
    start_fmt = confirmed_start.astimezone(tz).strftime("%A, %B %d, %Y at %I:%M %p")

    reply_body = (
        f"Hi {analysis.requester_name or 'there'},\n\n"
        f"The meeting has been confirmed for **{start_fmt}** ({conn.timezone}).\n\n"
        f"A Google Calendar invite has been sent to all attendees.\n"
    )
    if meet_link:
        reply_body += f"Google Meet link: {meet_link}\n"
    reply_body += f"\nBest regards,\n{user_name}"

    latest = messages[-1]
    send_reply(
        service=gmail,
        thread_id=thread_id,
        original_message_id=latest["message_id"],
        to=analysis.requester_email or latest["from"],
        subject=subject,
        body_text=reply_body,
    )

    # Update DB
    if not pt:
        pt = ProcessedThread(
            connection_id=conn.id,
            thread_id=thread_id,
            subject=subject,
            status="event_created",
            requester_email=analysis.requester_email,
            requester_name=analysis.requester_name,
            meeting_duration_minutes=duration,
            confirmed_slot=confirmed_start,
            calendar_event_id=event.get("id", ""),
            last_message_id=latest_msg_id,
        )
        db.add(pt)
    else:
        pt.status = "event_created"
        pt.confirmed_slot = confirmed_start
        pt.calendar_event_id = event.get("id", "")
        pt.last_message_id = latest_msg_id

    mark_thread_read(gmail, thread_id)
    db.commit()
    logger.info(
        "[EVENT] Meeting created for thread_id=%s — "
        "event_id=%s, meet=%s, time=%s",
        thread_id, event.get("id"), meet_link or "N/A", start_fmt,
    )


# ── Job management ───────────────────────────────────────────────────────────

def ensure_job_for_connection(connection_id: int) -> None:
    """Add (or replace) the periodic job for one connection."""
    job_id = f"conn_{connection_id}"
    _scheduler.add_job(
        _process_connection,
        "interval",
        minutes=CRON_INTERVAL_MINUTES,
        id=job_id,
        args=[connection_id],
        replace_existing=True,
    )
    logger.info(
        "[SCHEDULER] Job registered — job_id=%s, interval=%d min",
        job_id, CRON_INTERVAL_MINUTES,
    )


def remove_job_for_connection(connection_id: int) -> None:
    """Remove the periodic job for one connection."""
    job_id = f"conn_{connection_id}"
    try:
        _scheduler.remove_job(job_id)
        logger.info("[SCHEDULER] Job removed — job_id=%s", job_id)
    except Exception:
        logger.debug("[SCHEDULER] Job %s not found (already removed?)", job_id)


def start_all_jobs() -> None:
    """
    Called on application startup — schedule jobs for every existing
    connection in the database.
    """
    db = get_session_factory()()
    try:
        connections = db.query(Connection).all()
        if connections:
            logger.info(
                "[SCHEDULER] Restoring jobs for %d existing connection(s) ...",
                len(connections),
            )
            for conn in connections:
                logger.info(
                    "[SCHEDULER] Registering job for %s (connection_id=%s)",
                    conn.email, conn.id,
                )
                ensure_job_for_connection(conn.id)
        else:
            logger.info("[SCHEDULER] No existing connections — no jobs to restore")
        logger.info(
            "[SCHEDULER] Startup complete — %d job(s) scheduled", len(connections),
        )
    finally:
        db.close()
