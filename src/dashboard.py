"""
Dashboard routes — HTML page + API endpoints for managing connections.
"""

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from src.config import BASE_URL
from src.database import get_db
from src.models import Connection
from src.schemas import ConnectionOut

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    """Render the main dashboard page."""
    connections = db.query(Connection).order_by(Connection.created_at.desc()).all()
    logger.info(
        "[DASHBOARD] Dashboard viewed — %d connection(s) displayed", len(connections),
    )
    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "connections": connections,
            "base_url": BASE_URL,
        },
    )


@router.get("/api/connections", response_model=list[ConnectionOut])
def list_connections(db: Session = Depends(get_db)):
    """JSON list of all connections."""
    connections = db.query(Connection).order_by(Connection.created_at.desc()).all()
    logger.info("[API] Listed %d connection(s)", len(connections))
    return connections


@router.delete("/api/connections/{connection_id}")
def delete_connection(connection_id: int, db: Session = Depends(get_db)):
    """Remove a connection and stop its scheduler job."""
    conn = db.get(Connection, connection_id)
    if not conn:
        logger.warning(
            "[API] Attempted to delete connection_id=%s — not found",
            connection_id,
        )
        return {"detail": "not found"}

    email = conn.email
    logger.info(
        "[API] Deleting connection — id=%s, email=%s", connection_id, email,
    )

    from src.scheduler import remove_job_for_connection
    remove_job_for_connection(connection_id)

    db.delete(conn)
    db.commit()
    logger.info(
        "[API] Connection deleted — id=%s, email=%s, scheduler job removed",
        connection_id, email,
    )
    return {"detail": "deleted"}
