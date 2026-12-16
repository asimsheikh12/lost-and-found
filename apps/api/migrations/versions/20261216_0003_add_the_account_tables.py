"""Add the account tables: transit operators, service counters, staff and public accounts.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # noqa: F401  (autogenerate writes Vector columns with this prefix)
import sqlalchemy as sa  # noqa: F401
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "public_accounts",
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column(
            "is_email_verified", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "is_flagged_for_review", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("flag_cleared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_public_accounts")),
    )
    op.create_index(
        "uq_public_accounts_email_lower",
        "public_accounts",
        [sa.literal_column("lower(email)")],
        unique=True,
    )
    op.create_table(
        "transit_operators",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "unclaimed_after_days", sa.Integer(), server_default=sa.text("30"), nullable=False
        ),
        sa.Column(
            "lost_report_expires_after_days",
            sa.Integer(),
            server_default=sa.text("45"),
            nullable=False,
        ),
        sa.Column(
            "collector_data_retention_days",
            sa.Integer(),
            server_default=sa.text("90"),
            nullable=False,
        ),
        sa.Column(
            "photo_retention_days", sa.Integer(), server_default=sa.text("180"), nullable=False
        ),
        sa.Column("transfer_to_central_after_hours", sa.Integer(), nullable=True),
        sa.Column("help_contact", sa.Text(), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transit_operators")),
    )
    op.create_table(
        "service_counters",
        sa.Column("transit_operator_id", sa.Uuid(), nullable=False),
        sa.Column("short_code", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("station_name", sa.Text(), nullable=False),
        sa.Column("line_name", sa.Text(), nullable=True),
        sa.Column("opening_hours", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("location_note", sa.Text(), nullable=False),
        sa.Column("map_url", sa.Text(), nullable=True),
        sa.Column("phone", sa.Text(), nullable=False),
        sa.Column(
            "is_central_office", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["transit_operator_id"],
            ["transit_operators.id"],
            name=op.f("fk_service_counters_transit_operator_id_transit_operators"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_service_counters")),
        sa.UniqueConstraint(
            "id", "transit_operator_id", name=op.f("uq_service_counters_id_transit_operator_id")
        ),
        sa.UniqueConstraint("short_code", name=op.f("uq_service_counters_short_code")),
    )
    op.create_index(
        "uq_service_counters_transit_operator_id_central_office",
        "service_counters",
        ["transit_operator_id"],
        unique=True,
        postgresql_where=sa.text("is_central_office"),
    )
    op.create_table(
        "staff_accounts",
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("transit_operator_id", sa.Uuid(), nullable=False),
        sa.Column("service_counter_id", sa.Uuid(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(role = 'counter_staff') = (service_counter_id IS NOT NULL)",
            name=op.f("ck_staff_accounts_service_counter_matches_role"),
        ),
        sa.CheckConstraint(
            "role IN ('counter_staff', 'supervisor')", name=op.f("ck_staff_accounts_role")
        ),
        sa.ForeignKeyConstraint(
            ["service_counter_id", "transit_operator_id"],
            ["service_counters.id", "service_counters.transit_operator_id"],
            name=op.f("fk_staff_accounts_service_counter_id_service_counters"),
        ),
        sa.ForeignKeyConstraint(
            ["transit_operator_id"],
            ["transit_operators.id"],
            name=op.f("fk_staff_accounts_transit_operator_id_transit_operators"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_staff_accounts")),
        sa.UniqueConstraint("username", name=op.f("uq_staff_accounts_username")),
    )


def downgrade() -> None:
    op.drop_table("staff_accounts")
    op.drop_index(
        "uq_service_counters_transit_operator_id_central_office",
        table_name="service_counters",
        postgresql_where=sa.text("is_central_office"),
    )
    op.drop_table("service_counters")
    op.drop_table("transit_operators")
    op.drop_index("uq_public_accounts_email_lower", table_name="public_accounts")
    op.drop_table("public_accounts")
