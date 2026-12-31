"""capture source_record

Revision ID: 0003_capture
Revises: 0002_identity
Create Date: 2026-12-13
"""

from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision: str = "0003_capture"
down_revision: str | None = "0002_identity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "source_record",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("source_connection_id", sa.String(length=36), nullable=True),
        sa.Column("platform_message_id", sa.String(length=256), nullable=True),
        sa.Column("platform_event_id", sa.String(length=256), nullable=True),
        sa.Column("record_kind", sa.String(length=16), nullable=False),
        sa.Column("privacy_level", sa.String(length=16), nullable=False),
        sa.Column("current_text", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("content_version", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("record_date", sa.String(length=10), nullable=False),
        sa.Column("record_timezone", sa.String(length=64), nullable=False),
        sa.Column("event_time_precision", sa.String(length=16), nullable=False),
        sa.Column("event_time_value", sa.String(length=32), nullable=True),
        sa.Column("event_time_text", sa.String(length=200), nullable=True),
        sa.Column("event_time_status", sa.String(length=16), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delete_scope_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["app_user.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("owner_id <> ''", name="ck_source_record_owner_nonempty"),
        sa.CheckConstraint(
            "source_type IN ('WEB', 'FEISHU')", name="ck_source_record_source_type"
        ),
        sa.CheckConstraint(
            "record_kind IN ('UNCLASSIFIED', 'MEMORY', 'KNOWLEDGE')",
            name="ck_source_record_kind",
        ),
        sa.CheckConstraint(
            "privacy_level IN ('NORMAL', 'STRICT')", name="ck_source_record_privacy"
        ),
        sa.CheckConstraint("length(current_text) > 0", name="ck_source_record_text_nonempty"),
        sa.CheckConstraint(
            "length(content_hash) = 64 AND content_hash NOT GLOB '*[^0-9a-f]*'",
            name="ck_source_record_content_hash",
        ),
        sa.CheckConstraint("content_version >= 1", name="ck_source_record_content_version"),
        sa.CheckConstraint("version >= 1", name="ck_source_record_version"),
        sa.CheckConstraint(
            "record_timezone = 'Asia/Shanghai'", name="ck_source_record_timezone"
        ),
        sa.CheckConstraint(
            "event_time_precision IN "
            "('UNKNOWN', 'YEAR', 'MONTH', 'DATE', 'AGE_RANGE', 'FUZZY')",
            name="ck_source_record_event_precision",
        ),
        sa.CheckConstraint(
            "event_time_status IN ('NONE', 'USER_CONFIRMED', 'CANDIDATE', 'CONFLICT')",
            name="ck_source_record_event_status",
        ),
        sa.CheckConstraint(
            "(event_time_precision = 'UNKNOWN' AND event_time_value IS NULL) OR "
            "(event_time_precision = 'YEAR' AND event_time_value GLOB '[0-9][0-9][0-9][0-9]') OR "
            "(event_time_precision = 'MONTH' AND event_time_value GLOB "
            "'[0-9][0-9][0-9][0-9]-[0-9][0-9]') OR "
            "(event_time_precision = 'DATE' AND event_time_value GLOB "
            "'[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]') OR "
            "(event_time_precision IN ('AGE_RANGE', 'FUZZY') AND event_time_value IS NULL)",
            name="ck_source_record_event_value_shape",
        ),
        sa.CheckConstraint(
            "(event_time_precision = 'UNKNOWN' AND event_time_status = 'NONE') OR "
            "(event_time_precision <> 'UNKNOWN' AND event_time_status <> 'NONE')",
            name="ck_source_record_event_status_match",
        ),
    )
    op.create_index(
        "ix_source_record_owner_date_received",
        "source_record",
        ["owner_id", "deleted_at", "record_date", "received_at"],
    )
    op.create_index(
        "ix_source_record_owner_kind_date",
        "source_record",
        ["owner_id", "record_kind", "deleted_at", "record_date"],
    )
    op.create_index(
        "ix_source_record_owner_privacy",
        "source_record",
        ["owner_id", "privacy_level", "deleted_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_source_record_owner_privacy", table_name="source_record")
    op.drop_index("ix_source_record_owner_kind_date", table_name="source_record")
    op.drop_index("ix_source_record_owner_date_received", table_name="source_record")
    op.drop_table("source_record")
