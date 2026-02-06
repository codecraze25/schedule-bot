"""initial schema

Revision ID: 25ff21b5ada7
Revises: 
Create Date: 2026-02-05 23:21:38.761840

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '25ff21b5ada7'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create connections and processed_threads tables."""
    op.create_table(
        "connections",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(320), unique=True, nullable=False),
        sa.Column("display_name", sa.String(255), server_default=""),
        sa.Column("access_token", sa.Text, nullable=False),
        sa.Column("refresh_token", sa.Text, nullable=False),
        sa.Column("token_expiry", sa.DateTime, nullable=True),
        sa.Column("scopes", sa.Text, server_default=""),
        sa.Column("timezone", sa.String(64), server_default="America/New_York"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("last_checked_at", sa.DateTime, nullable=True),
    )

    op.create_table(
        "processed_threads",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "connection_id",
            sa.Integer,
            sa.ForeignKey("connections.id"),
            nullable=False,
        ),
        sa.Column("thread_id", sa.String(64), nullable=False),
        sa.Column("subject", sa.String(998), server_default=""),
        sa.Column("status", sa.String(32), server_default="pending"),
        sa.Column("requester_email", sa.String(320), server_default=""),
        sa.Column("requester_name", sa.String(255), server_default=""),
        sa.Column("meeting_duration_minutes", sa.Integer, server_default="30"),
        sa.Column("proposed_slots", sa.JSON, nullable=True),
        sa.Column("confirmed_slot", sa.DateTime, nullable=True),
        sa.Column("calendar_event_id", sa.String(255), nullable=True),
        sa.Column("last_message_id", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("connection_id", "thread_id", name="uq_conn_thread"),
    )


def downgrade() -> None:
    """Drop processed_threads and connections tables."""
    op.drop_table("processed_threads")
    op.drop_table("connections")
