"""
Gmail API helpers — thread-based fetching, reading, and replying.
"""

import base64
import logging
from datetime import datetime, timezone
from email.mime.text import MIMEText
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build, Resource

from src.config import GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, SCOPES

logger = logging.getLogger(__name__)


# ── Credentials helpers ─────────────────────────────────────────────────────

def build_credentials(
    access_token: str,
    refresh_token: str,
    token_expiry: datetime | None = None) -> Credentials:
    """Construct a ``Credentials`` object from stored tokens."""
    creds = Credentials(
        token=access_token,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
        scopes=SCOPES,
    )
    if token_expiry:
        creds.expiry = (
            token_expiry.replace(tzinfo=None)
            if token_expiry.tzinfo
            else token_expiry
        )
    return creds


def refresh_if_needed(creds: Credentials) -> bool:
    """Refresh the access token if expired.  Returns ``True`` if refreshed."""
    if creds.expired and creds.refresh_token:
        logger.debug("[GMAIL] Access token expired — refreshing ...")
        creds.refresh(Request())
        logger.info("[GMAIL] Access token refreshed successfully")
        return True
    return False


def get_gmail_service(creds: Credentials) -> Resource:
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


# ── Message / thread helpers ────────────────────────────────────────────────

def list_unread_messages(
    service: Resource, max_results: int = 50,
) -> list[dict]:
    """
    Return unread message stubs ``{id, threadId}`` ordered newest-first.

    Uses the Gmail messages.list endpoint with ``is:unread`` so we get
    individual emails rather than thread stubs.
    """
    logger.info("[GMAIL] Fetching unread messages (max_results=%d) ...", max_results)
    resp = (
        service.users()
        .messages()
        .list(userId="me", q="is:unread", maxResults=max_results)
        .execute()
    )
    messages = resp.get("messages", [])
    logger.info("[GMAIL] Found %d unread message(s)", len(messages))
    return messages


def list_threads(service: Resource, query: str = "is:unread",
                 max_results: int = 20) -> list[dict]:
    """Return thread stubs ``{id, snippet, historyId}``."""
    logger.debug("[GMAIL] Listing threads — query=%r, max_results=%d", query, max_results)
    resp = (
        service.users()
        .threads()
        .list(userId="me", q=query, maxResults=max_results)
        .execute()
    )
    threads = resp.get("threads", [])
    logger.debug("[GMAIL] Gmail API returned %d thread stub(s)", len(threads))
    return threads


def get_thread(service: Resource, thread_id: str) -> dict:
    """Fetch a full thread including all messages."""
    logger.debug("[GMAIL] Fetching full thread thread_id=%s", thread_id)
    return (
        service.users()
        .threads()
        .get(userId="me", id=thread_id, format="full")
        .execute()
    )


def parse_message(raw_msg: dict) -> dict[str, Any]:
    """Extract useful fields from a raw Gmail message resource."""
    headers = {
        h["name"].lower(): h["value"]
        for h in raw_msg.get("payload", {}).get("headers", [])
    }
    body = _extract_plain_body(raw_msg.get("payload", {}))
    return {
        "id": raw_msg["id"],
        "threadId": raw_msg.get("threadId", ""),
        "from": headers.get("from", ""),
        "to": headers.get("to", ""),
        "subject": headers.get("subject", ""),
        "date": headers.get("date", ""),
        "message_id": headers.get("message-id", ""),
        "body": body,
        "snippet": raw_msg.get("snippet", ""),
    }


def _extract_plain_body(payload: dict) -> str:
    """Walk MIME parts and return the plain-text body."""
    plain = ""

    def _walk(part: dict):
        nonlocal plain
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain":
            plain = base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
        for sub in part.get("parts", []):
            _walk(sub)

    _walk(payload)
    return plain


def format_thread_for_llm(messages: list[dict]) -> str:
    """Build a human-readable transcript of the thread for the LLM prompt."""
    parts: list[str] = []
    for m in messages:
        parts.append(
            f"From: {m['from']}\n"
            f"Date: {m['date']}\n"
            f"Subject: {m['subject']}\n"
            f"\n{m['body']}\n"
            f"{'---' * 20}"
        )
    return "\n".join(parts)


# ── Sending replies ─────────────────────────────────────────────────────────

def send_reply(
    service: Resource,
    thread_id: str,
    original_message_id: str,
    to: str,
    subject: str,
    body_text: str,
) -> dict:
    """
    Send a reply within an existing thread.

    Sets ``In-Reply-To`` and ``References`` headers so Gmail keeps the
    message in the same thread.
    """
    logger.info(
        "[GMAIL] Sending reply — thread_id=%s, to=%s, subject=%r",
        thread_id, to, subject,
    )
    msg = MIMEText(body_text)
    msg["to"] = to
    msg["subject"] = f"Re: {subject}" if not subject.lower().startswith("re:") else subject
    msg["In-Reply-To"] = original_message_id
    msg["References"] = original_message_id

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    sent = (
        service.users()
        .messages()
        .send(userId="me", body={"raw": raw, "threadId": thread_id})
        .execute()
    )
    logger.info(
        "[GMAIL] Reply sent successfully — message_id=%s, thread_id=%s",
        sent["id"], thread_id,
    )
    return sent


# ── Mark as read ────────────────────────────────────────────────────────────

def mark_thread_read(service: Resource, thread_id: str) -> None:
    """Remove the UNREAD label from every message in the thread."""
    logger.debug("[GMAIL] Marking thread as read — thread_id=%s", thread_id)
    service.users().threads().modify(
        userId="me",
        id=thread_id,
        body={"removeLabelIds": ["UNREAD"]},
    ).execute()
