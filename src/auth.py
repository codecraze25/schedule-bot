"""
Google OAuth 2.0 web-application flow.

Routes:
    GET  /auth/google          -> redirect user to Google consent screen
    GET  /auth/google-callback -> exchange code, store connection, redirect to dashboard
"""

import logging

import httpx
from fastapi import APIRouter, Request, Depends
from fastapi.responses import RedirectResponse
from google_auth_oauthlib.flow import Flow
from sqlalchemy.orm import Session

from src.config import (
    GOOGLE_CLIENT_ID,
    GOOGLE_CLIENT_SECRET,
    SCOPES,
    REDIRECT_URI,
    BASE_URL,
)
from src.database import get_db
from src.models import Connection

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

# ── helpers ──────────────────────────────────────────────────────────────────

def _build_flow() -> Flow:
    """Construct a google-auth-oauthlib Flow from env variables."""
    client_config = {
        "web": {
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [REDIRECT_URI],
        }
    }
    flow = Flow.from_client_config(client_config, scopes=SCOPES)
    flow.redirect_uri = REDIRECT_URI
    return flow


async def _fetch_userinfo(access_token: str) -> dict:
    """Call Google userinfo endpoint to get email + name."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        resp.raise_for_status()
        return resp.json()


# ── routes ───────────────────────────────────────────────────────────────────

@router.get("/google")
async def google_login(request: Request):
    """Redirect the user to Google's OAuth consent screen."""
    logger.info("[AUTH] User initiating Google OAuth login from %s", request.client.host)
    flow = _build_flow()
    authorization_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    # Store state in session (cookie) so we can verify on callback
    request.session["oauth_state"] = state
    logger.debug("[AUTH] OAuth state stored in session, redirecting to Google")
    return RedirectResponse(authorization_url)


@router.get("/google-callback")
async def google_callback(
    request: Request,
    code: str,
    db: Session = Depends(get_db),
):
    """Exchange the authorisation code for tokens and persist the connection."""
    logger.info("[AUTH] OAuth callback received — exchanging authorisation code ...")

    flow = _build_flow()
    flow.fetch_token(code=code)
    credentials = flow.credentials
    logger.debug("[AUTH] Token exchange successful")

    # Fetch user info
    logger.debug("[AUTH] Fetching user info from Google ...")
    userinfo = await _fetch_userinfo(credentials.token)
    email = userinfo.get("email", "")
    display_name = userinfo.get("name", "")

    # Upsert connection
    conn = db.query(Connection).filter_by(email=email).first()
    if conn:
        logger.info(
            "[AUTH] Reconnecting existing user: %s (%s) — updating tokens",
            display_name, email,
        )
        conn.access_token = credentials.token
        conn.refresh_token = credentials.refresh_token or conn.refresh_token
        conn.token_expiry = credentials.expiry
        conn.display_name = display_name
        conn.scopes = " ".join(credentials.scopes or [])
    else:
        logger.info(
            "[AUTH] New user connected: %s (%s)",
            display_name, email,
        )
        conn = Connection(
            email=email,
            display_name=display_name,
            access_token=credentials.token,
            refresh_token=credentials.refresh_token or "",
            token_expiry=credentials.expiry,
            scopes=" ".join(credentials.scopes or []),
        )
        db.add(conn)

    db.commit()
    db.refresh(conn)
    logger.info(
        "[AUTH] Connection saved — id=%s, email=%s, scopes=%d granted",
        conn.id, conn.email, len((conn.scopes or "").split()),
    )

    # Schedule the cron job for this connection (imported lazily to avoid
    # circular imports — scheduler imports models which imports database).
    from src.scheduler import ensure_job_for_connection
    ensure_job_for_connection(conn.id)

    # Redirect back to dashboard
    return RedirectResponse(f"{BASE_URL}/dashboard", status_code=302)
