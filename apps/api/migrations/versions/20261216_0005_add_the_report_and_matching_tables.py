"""Add the report and matching tables: lost reports, assistant conversations, match candidates.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # noqa: F401  (autogenerate writes Vector columns with this prefix)
import sqlalchemy as sa  # noqa: F401
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "assistant_conversations",
        sa.Column("public_account_id", sa.Uuid(), nullable=True),
        sa.Column("anonymous_device_id", sa.Text(), nullable=True),
        sa.Column(
            "last_message_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "public_account_id IS NOT NULL OR anonymous_device_id IS NOT NULL",
            name=op.f("ck_assistant_conversations_has_account_or_device"),
        ),
        sa.ForeignKeyConstraint(
            ["public_account_id"],
            ["public_accounts.id"],
            name=op.f("fk_assistant_conversations_public_account_id_public_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assistant_conversations")),
    )
    op.create_table(
        "lost_reports",
        sa.Column("reporter_id", sa.Uuid(), nullable=True),
        sa.Column("filed_by_staff_id", sa.Uuid(), nullable=True),
        sa.Column("report_code", sa.Text(), nullable=False),
        sa.Column("transit_operator_id", sa.Uuid(), nullable=False),
        sa.Column("original_text", sa.Text(), nullable=True),
        sa.Column("english_text", sa.Text(), nullable=True),
        sa.Column("category_slug", sa.Text(), nullable=True),
        sa.Column("colour", sa.Text(), nullable=True),
        sa.Column("brand", sa.Text(), nullable=True),
        sa.Column("specific_details", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("lost_on", sa.Date(), nullable=True),
        sa.Column("lost_location", sa.Text(), nullable=True),
        sa.Column(
            "extraction_failed_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("renewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("search_text", sa.Text(), nullable=True),
        sa.Column("embedding", pgvector.sqlalchemy.vector.VECTOR(dim=384), nullable=True),
        sa.Column(
            "search_text_tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('simple', coalesce(search_text, ''))", persisted=True),
            nullable=False,
        ),
        sa.Column("embedding_model", sa.Text(), nullable=True),
        sa.Column("matched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "match_failed_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status IN ('resolved', 'withdrawn', 'expired')) = (closed_at IS NOT NULL)",
            name=op.f("ck_lost_reports_closed_at_when_final"),
        ),
        sa.CheckConstraint(
            "category_slug IN ('phone', 'wallet', 'bag', 'keys', 'id_document', 'laptop', 'bottle', 'umbrella', 'clothing', 'jewellery', 'other')",
            name=op.f("ck_lost_reports_category_slug"),
        ),
        sa.CheckConstraint(
            "status <> 'open' OR expires_at IS NOT NULL",
            name=op.f("ck_lost_reports_open_has_expiry"),
        ),
        sa.CheckConstraint(
            "status IN ('processing', 'open', 'resolved', 'withdrawn', 'expired')",
            name=op.f("ck_lost_reports_status"),
        ),
        sa.CheckConstraint(
            "reporter_id IS NOT NULL OR filed_by_staff_id IS NOT NULL",
            name=op.f("ck_lost_reports_has_reporter_or_staff"),
        ),
        sa.ForeignKeyConstraint(
            ["filed_by_staff_id"],
            ["staff_accounts.id"],
            name=op.f("fk_lost_reports_filed_by_staff_id_staff_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["reporter_id"],
            ["public_accounts.id"],
            name=op.f("fk_lost_reports_reporter_id_public_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["transit_operator_id"],
            ["transit_operators.id"],
            name=op.f("fk_lost_reports_transit_operator_id_transit_operators"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lost_reports")),
        sa.UniqueConstraint("report_code", name=op.f("uq_lost_reports_report_code")),
    )
    op.create_index(
        "ix_lost_reports_search_text_tsv",
        "lost_reports",
        ["search_text_tsv"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_table(
        "match_candidates",
        sa.Column("found_item_id", sa.Uuid(), nullable=False),
        sa.Column("lost_report_id", sa.Uuid(), nullable=False),
        sa.Column("fused_score", sa.REAL(), nullable=True),
        sa.Column("model_verdict", sa.Text(), nullable=True),
        sa.Column("model_reason_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("reviewed_by_staff_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "model_verdict IN ('same', 'maybe', 'different')",
            name=op.f("ck_match_candidates_model_verdict"),
        ),
        sa.CheckConstraint(
            "status IN ('released_to_reporter', 'dismissed_by_reporter', 'awaiting_staff_check', 'dismissed_by_staff', 'ruled_out_by_model', 'confirmed_by_claim', 'closed_report_ended', 'closed_item_unavailable')",
            name=op.f("ck_match_candidates_status"),
        ),
        sa.ForeignKeyConstraint(
            ["found_item_id"],
            ["found_items.id"],
            name=op.f("fk_match_candidates_found_item_id_found_items"),
        ),
        sa.ForeignKeyConstraint(
            ["lost_report_id"],
            ["lost_reports.id"],
            name=op.f("fk_match_candidates_lost_report_id_lost_reports"),
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_staff_id"],
            ["staff_accounts.id"],
            name=op.f("fk_match_candidates_reviewed_by_staff_id_staff_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_match_candidates")),
        sa.UniqueConstraint(
            "found_item_id",
            "lost_report_id",
            name=op.f("uq_match_candidates_found_item_id_lost_report_id"),
        ),
    )


def downgrade() -> None:
    op.drop_table("match_candidates")
    op.drop_index(
        "ix_lost_reports_search_text_tsv", table_name="lost_reports", postgresql_using="gin"
    )
    op.drop_table("lost_reports")
    op.drop_table("assistant_conversations")
