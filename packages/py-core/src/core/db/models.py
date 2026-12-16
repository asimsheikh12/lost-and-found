"""ORM models. After changing one, generate a migration: `pnpm db:revision "what changed"`.

The schema is described in CAPSTONE_ARCHITECTURE.md section 5. Every column is NOT NULL unless
its type says `| None`. Foreign keys use Postgres's default NO ACTION rule: nothing cascades.
"""

import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.db.base import Base

# Must match the output size of EMBEDDING_MODEL (BAAI/bge-small-en-v1.5 gives 384).
# Changing the embedding model means a migration that changes every vector column and re-embeds.
EMBEDDING_DIM = 384

STAFF_ROLES = ("counter_staff", "supervisor")


def one_of(column: str, values: Iterable[str]) -> str:
    """SQL for a CHECK that `column` holds one of `values`, built from the Python tuple."""
    return f"{column} IN ({', '.join(f"'{v}'" for v in values)})"


class _Row:
    """The columns every table has."""

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, server_default=text("gen_random_uuid()")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class TransitOperator(_Row, Base):
    """The organisation that runs a group of counters. Policy lives here."""

    __tablename__ = "transit_operators"

    name: Mapped[str]
    unclaimed_after_days: Mapped[int] = mapped_column(server_default=text("30"))
    lost_report_expires_after_days: Mapped[int] = mapped_column(server_default=text("45"))
    collector_data_retention_days: Mapped[int] = mapped_column(server_default=text("90"))
    photo_retention_days: Mapped[int] = mapped_column(server_default=text("180"))
    transfer_to_central_after_hours: Mapped[int | None]  # None: this operator doesn't transfer
    help_contact: Mapped[str]  # shown when the system can't help any further


class ServiceCounter(_Row, Base):
    """A place where staff take in and hold found items."""

    __tablename__ = "service_counters"
    __table_args__ = (
        # Target of the composite foreign key on staff_accounts.
        UniqueConstraint("id", "transit_operator_id"),
        Index(
            "uq_service_counters_transit_operator_id_central_office",
            "transit_operator_id",
            unique=True,
            postgresql_where=text("is_central_office"),
        ),
    )

    transit_operator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transit_operators.id"))
    short_code: Mapped[str] = mapped_column(unique=True)  # "NDLS-1", printed on shelf tags
    display_name: Mapped[str]
    station_name: Mapped[str]
    line_name: Mapped[str | None]
    # Weekly hours in IST: {"mon": [["06:00", "22:00"]], ...}
    opening_hours: Mapped[dict[str, Any]] = mapped_column(JSONB)
    location_note: Mapped[str]  # where the counter is inside the station
    map_url: Mapped[str | None]
    phone: Mapped[str]
    is_central_office: Mapped[bool] = mapped_column(server_default=false())


class StaffAccount(_Row, Base):
    """Created by the seed script only (section 14)."""

    __tablename__ = "staff_accounts"
    __table_args__ = (
        CheckConstraint(one_of("role", STAFF_ROLES), name="role"),
        # Counter staff belong to a counter; supervisors cover the whole operator.
        CheckConstraint(
            "(role = 'counter_staff') = (service_counter_id IS NOT NULL)",
            name="service_counter_matches_role",
        ),
        # Keeps a staff member's counter inside their own operator.
        ForeignKeyConstraint(
            ["service_counter_id", "transit_operator_id"],
            ["service_counters.id", "service_counters.transit_operator_id"],
        ),
    )

    username: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    role: Mapped[str]
    transit_operator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transit_operators.id"))
    service_counter_id: Mapped[uuid.UUID | None]
    is_active: Mapped[bool] = mapped_column(server_default=true())


class PublicAccount(_Row, Base):
    """Anyone from the public who reports or claims."""

    __tablename__ = "public_accounts"
    __table_args__ = (
        Index("uq_public_accounts_email_lower", func.lower(text("email")), unique=True),
    )

    email: Mapped[str]
    is_email_verified: Mapped[bool] = mapped_column(server_default=false())
    is_flagged_for_review: Mapped[bool] = mapped_column(server_default=false())
    flag_cleared_at: Mapped[datetime | None]  # only claims closed after this count towards a flag
