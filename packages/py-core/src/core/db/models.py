"""ORM models. After changing one, generate a migration: `pnpm db:revision "what changed"`.

The schema is described in CAPSTONE_ARCHITECTURE.md section 5. Every column is NOT NULL unless
its type says `| None`. Foreign keys use Postgres's default NO ACTION rule: nothing cascades.
"""

import uuid
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    Sequence,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB, REAL, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from core.db.base import Base
from core.lostfound.categories import CATEGORIES, DETAIL_KINDS

# Must match the output size of EMBEDDING_MODEL (BAAI/bge-small-en-v1.5 gives 384).
# Changing the embedding model means a migration that changes every vector column and re-embeds.
EMBEDDING_DIM = 384

STAFF_ROLES = ("counter_staff", "supervisor")
FOUND_ITEM_STATUSES = (
    "awaiting_description",
    "awaiting_review",
    "held",
    "in_transit",
    "unclaimed",
    "returned_to_owner",
    "disposed",
    "voided",
)
DRAFT_STATUSES = ("awaiting_description", "awaiting_review")
DISPOSAL_METHODS = ("auction", "donation", "police", "other")
QUESTION_SOURCES = ("generated", "template")
LOST_REPORT_STATUSES = ("processing", "open", "resolved", "withdrawn", "expired")
FINAL_REPORT_STATUSES = ("resolved", "withdrawn", "expired")
MODEL_VERDICTS = ("same", "maybe", "different")
MATCH_CANDIDATE_STATUSES = (
    "released_to_reporter",
    "dismissed_by_reporter",
    "awaiting_staff_check",
    "dismissed_by_staff",
    "ruled_out_by_model",
    "confirmed_by_claim",
    "closed_report_ended",
    "closed_item_unavailable",
)
CUSTODY_EVENT_TYPES = (
    "handed_in",
    "transfer_sent",
    "transfer_received",
    "transfer_cancelled",
    "marked_unclaimed",
    "marked_missing",
    "marked_found",
    "returned_to_owner",
    "disposed",
    "voided",
)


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


# Python formats the next value as LF-2026-00412 (custody.py). Alembic doesn't create
# standalone sequences, so migration 0004 creates it by hand.
found_item_reference_seq = Sequence("found_item_reference_seq", metadata=Base.metadata)

# Postgres won't let one generated column read another, so public_text and public_text_tsv
# both use this expression. Changing it needs a hand-written migration.
_PUBLIC_TEXT = (
    "replace(coalesce(category_slug, ''), '_', ' ') || ' ' || coalesce(colour, '') || ' ' || "
    "coalesce(brand, '') || ' ' || coalesce(found_location, '') || ' ' || "
    "coalesce(public_summary, '')"
)


class FoundItem(_Row, Base):
    """One row per item handed in. Only core/lostfound/custody.py changes its status,
    counters, transfer columns and question set versions (section 5.7)."""

    __tablename__ = "found_items"
    __table_args__ = (
        CheckConstraint(one_of("status", FOUND_ITEM_STATUSES), name="status"),
        CheckConstraint(one_of("category_slug", CATEGORIES), name="category_slug"),
        CheckConstraint(one_of("disposal_method", DISPOSAL_METHODS), name="disposal_method"),
        # The hidden-details matching rule depends on hand-in time never changing (section 8).
        CheckConstraint("handed_in_at = created_at", name="handed_in_at_is_created_at"),
        CheckConstraint(
            "(status = 'in_transit') = (destination_service_counter_id IS NOT NULL)",
            name="destination_only_in_transit",
        ),
        CheckConstraint(
            "(destination_service_counter_id IS NULL) = (transfer_sent_at IS NULL)",
            name="transfer_sent_at_with_destination",
        ),
        CheckConstraint(
            "destination_service_counter_id <> current_service_counter_id",
            name="destination_is_another_counter",
        ),
        CheckConstraint(
            "(status IN ('voided', 'disposed')) = (status_reason IS NOT NULL)",
            name="status_reason_when_closed",
        ),
        CheckConstraint(
            "(status = 'disposed') = (disposal_method IS NOT NULL)",
            name="disposal_method_when_disposed",
        ),
        CheckConstraint("duplicate_of_found_item_id <> id", name="not_a_duplicate_of_itself"),
        CheckConstraint(
            "NOT (status = 'voided' AND reviewed_at IS NOT NULL) "
            "OR duplicate_of_found_item_id IS NOT NULL",
            name="confirmed_void_names_survivor",
        ),
        CheckConstraint(
            "missing_from_shelf_at IS NULL OR status IN ('held', 'unclaimed')",
            name="missing_only_on_shelf",
        ),
        CheckConstraint(
            f"{one_of('status', (*DRAFT_STATUSES, 'voided'))} OR ("
            "category_slug IS NOT NULL AND public_summary IS NOT NULL "
            "AND found_location IS NOT NULL AND reviewed_by_staff_id IS NOT NULL "
            "AND reviewed_at IS NOT NULL)",
            name="confirmed_item_is_complete",
        ),
        Index("ix_found_items_public_text_tsv", "public_text_tsv", postgresql_using="gin"),
    )

    reference_code: Mapped[str] = mapped_column(unique=True)
    category_slug: Mapped[str | None]
    colour: Mapped[str | None]
    brand: Mapped[str | None]
    public_summary: Mapped[str | None]  # shown to the public; never holds a hidden detail
    found_location: Mapped[str | None]
    handed_in_at: Mapped[datetime] = mapped_column(server_default=func.now())
    current_service_counter_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("service_counters.id"))
    destination_service_counter_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("service_counters.id")
    )
    transfer_sent_at: Mapped[datetime | None]
    shelf_location: Mapped[str | None]
    status: Mapped[str]
    status_reason: Mapped[str | None]  # staff only
    disposal_method: Mapped[str | None]
    duplicate_of_found_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("found_items.id")
    )
    latest_question_set_version: Mapped[int] = mapped_column(server_default=text("0"))
    current_question_set_version: Mapped[int | None]  # None while a set is being prepared
    claims_paused_at: Mapped[datetime | None]
    claims_resumed_at: Mapped[datetime | None]
    missing_from_shelf_at: Mapped[datetime | None]
    staff_note_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    vision_confidence: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    has_redaction_warning: Mapped[bool] = mapped_column(server_default=false())
    vision_failed_attempts: Mapped[int] = mapped_column(server_default=text("0"))
    public_text: Mapped[str] = mapped_column(Computed(_PUBLIC_TEXT, persisted=True))
    public_embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    public_text_tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed(f"to_tsvector('simple', {_PUBLIC_TEXT})", persisted=True)
    )
    embedding_model: Mapped[str | None]
    matched_at: Mapped[datetime | None]
    match_failed_attempts: Mapped[int] = mapped_column(server_default=text("0"))
    reviewed_by_staff_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("staff_accounts.id"))
    reviewed_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class FoundItemPhoto(_Row, Base):
    __tablename__ = "found_item_photos"

    found_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("found_items.id"))
    storage_key: Mapped[str]  # a path in the private photo store, never a public URL
    upload_sha256: Mapped[str] = mapped_column(index=True)  # duplicate photo check
    delete_at: Mapped[datetime | None]  # set when the item leaves; the purge job acts on it


class FoundItemHiddenDetail(_Row, Base):
    """Never updated in place: an edit sets removed_at and inserts a new row."""

    __tablename__ = "found_item_hidden_details"
    __table_args__ = (
        CheckConstraint(one_of("detail_kind", DETAIL_KINDS), name="detail_kind"),
        # Target of the composite foreign key on found_item_verification_questions.
        UniqueConstraint("id", "found_item_id"),
    )

    found_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("found_items.id"))
    detail_kind: Mapped[str]
    value_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)  # None once purged
    removed_at: Mapped[datetime | None]


class FoundItemVerificationQuestion(_Row, Base):
    """One fixed set of questions per item per version (section 5.7)."""

    __tablename__ = "found_item_verification_questions"
    __table_args__ = (
        CheckConstraint(one_of("source", QUESTION_SOURCES), name="source"),
        # Keeps the question on the same item as the detail it tests.
        ForeignKeyConstraint(
            ["hidden_detail_id", "found_item_id"],
            ["found_item_hidden_details.id", "found_item_hidden_details.found_item_id"],
            name="fk_found_item_verification_questions_hidden_detail",
        ),
        UniqueConstraint(
            "found_item_id",
            "question_set_version",
            "position",
            name="uq_found_item_verification_questions_position",
        ),
        UniqueConstraint(
            "found_item_id",
            "question_set_version",
            "hidden_detail_id",
            name="uq_found_item_verification_questions_hidden_detail",
        ),
        # Target of the composite foreign key on claim_answers.
        UniqueConstraint("id", "found_item_id"),
    )

    found_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("found_items.id"))
    question_set_version: Mapped[int]
    hidden_detail_id: Mapped[uuid.UUID]
    question_text: Mapped[str]
    source: Mapped[str]
    position: Mapped[int]
    withdrawn_at: Mapped[datetime | None]  # "Use the safe question instead"


class FoundItemCustodyEvent(_Row, Base):
    """The item's history. Append-only."""

    __tablename__ = "found_item_custody_events"
    __table_args__ = (
        CheckConstraint(one_of("event_type", CUSTODY_EVENT_TYPES), name="event_type"),
        # Only the daily job's marked_unclaimed has no staff member.
        CheckConstraint(
            "recorded_by_staff_id IS NOT NULL OR event_type = 'marked_unclaimed'",
            name="recorded_by_staff",
        ),
    )

    found_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("found_items.id"))
    event_type: Mapped[str]
    # Named by hand: the default names pass Postgres's 63-character limit.
    from_service_counter_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "service_counters.id", name="fk_found_item_custody_events_from_service_counter_id"
        )
    )
    to_service_counter_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("service_counters.id", name="fk_found_item_custody_events_to_service_counter_id")
    )
    recorded_by_staff_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("staff_accounts.id", name="fk_found_item_custody_events_recorded_by_staff_id")
    )


class LostReport(_Row, Base):
    """A lost report and the text matching uses. Only core/lostfound/reports.py changes its
    status. A submitted report is never edited: the passenger withdraws it and files a new one."""

    __tablename__ = "lost_reports"
    __table_args__ = (
        CheckConstraint(one_of("status", LOST_REPORT_STATUSES), name="status"),
        CheckConstraint(one_of("category_slug", CATEGORIES), name="category_slug"),
        # A walk-in's report filed by staff has no reporter until staff add an email.
        CheckConstraint(
            "reporter_id IS NOT NULL OR filed_by_staff_id IS NOT NULL", name="has_reporter_or_staff"
        ),
        CheckConstraint(
            f"({one_of('status', FINAL_REPORT_STATUSES)}) = (closed_at IS NOT NULL)",
            name="closed_at_when_final",
        ),
        CheckConstraint("status <> 'open' OR expires_at IS NOT NULL", name="open_has_expiry"),
        Index("ix_lost_reports_search_text_tsv", "search_text_tsv", postgresql_using="gin"),
    )

    reporter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("public_accounts.id"))
    filed_by_staff_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("staff_accounts.id"))
    report_code: Mapped[str] = mapped_column(unique=True)  # "R-4MX-9TP", stored as R4MX9TP
    transit_operator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transit_operators.id"))
    original_text: Mapped[str | None]  # the reporter's own words; None only after the purge
    english_text: Mapped[str | None]
    category_slug: Mapped[str | None]
    colour: Mapped[str | None]
    brand: Mapped[str | None]
    specific_details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    lost_on: Mapped[date | None]
    lost_location: Mapped[str | None]
    extraction_failed_attempts: Mapped[int] = mapped_column(server_default=text("0"))
    status: Mapped[str]
    expires_at: Mapped[datetime | None]
    renewed_at: Mapped[datetime | None]  # a report can be renewed once
    search_text: Mapped[str | None]
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    search_text_tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', coalesce(search_text, ''))", persisted=True)
    )
    embedding_model: Mapped[str | None]
    matched_at: Mapped[datetime | None]
    match_failed_attempts: Mapped[int] = mapped_column(server_default=text("0"))
    closed_at: Mapped[datetime | None]  # the purge counts from here
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class AssistantConversation(_Row, Base):
    """One report assistant chat. Its id is the LangGraph thread id; the messages and the
    report draft live in the checkpointer tables."""

    __tablename__ = "assistant_conversations"
    __table_args__ = (
        CheckConstraint(
            "public_account_id IS NOT NULL OR anonymous_device_id IS NOT NULL",
            name="has_account_or_device",
        ),
    )

    public_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("public_accounts.id"))
    anonymous_device_id: Mapped[str | None]  # the device id cookie
    last_message_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MatchCandidate(_Row, Base):
    """A found item and a lost report that might be the same thing. One row per pair, including
    pairs the model ruled out, so no pair is checked twice."""

    __tablename__ = "match_candidates"
    __table_args__ = (
        CheckConstraint(one_of("status", MATCH_CANDIDATE_STATUSES), name="status"),
        CheckConstraint(one_of("model_verdict", MODEL_VERDICTS), name="model_verdict"),
        UniqueConstraint("found_item_id", "lost_report_id"),
    )

    found_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("found_items.id"))
    lost_report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lost_reports.id"))
    fused_score: Mapped[float | None] = mapped_column(REAL)  # None when a claim created the row
    model_verdict: Mapped[str | None]
    model_reason_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    status: Mapped[str]
    # Who confirmed or dismissed a "maybe", for when an alert is disputed.
    reviewed_by_staff_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("staff_accounts.id")
    )
