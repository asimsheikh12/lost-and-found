"""ORM models. After changing one, generate a migration: `pnpm db:revision "what changed"`.

The schema is described in CAPSTONE_ARCHITECTURE.md section 5. Every column is NOT NULL unless
its type says `| None`. Foreign keys use Postgres's default NO ACTION rule: nothing cascades.
"""

import uuid
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any, Literal, get_args

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    ColumnElement,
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
from sqlalchemy.dialects.postgresql import INET, JSONB, REAL, TSVECTOR
from sqlalchemy.orm import InstrumentedAttribute, Mapped, mapped_column

from core.db.base import Base
from core.lostfound.categories import CATEGORIES, DETAIL_KINDS

# Must match the output size of EMBEDDING_MODEL (BAAI/bge-small-en-v1.5 gives 384).
# Changing the embedding model means a migration that changes every vector column and re-embeds.
EMBEDDING_DIM = 384

# Python None must be SQL NULL, not the JSON value null, or "IS NULL" checks silently pass.
_JSONB = JSONB(none_as_null=True)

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
DisposalMethod = Literal["auction", "donation", "police", "other"]
DISPOSAL_METHODS: tuple[DisposalMethod, ...] = get_args(DisposalMethod)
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
OPEN_MATCH_STATUSES = ("awaiting_staff_check", "released_to_reporter")
OPEN_CLAIM_STATUSES = ("awaiting_answers", "judging_answers", "awaiting_staff_decision")
CLAIM_STATUSES = (
    *OPEN_CLAIM_STATUSES,
    "approved",
    "rejected",
    "withdrawn",
    "expired_unanswered",
    "expired_no_show",
    "closed_item_unavailable",
)
RejectionReasonCode = Literal["proof_did_not_match", "no_photo_id", "could_not_confirm_owner"]
REJECTION_REASON_CODES: tuple[RejectionReasonCode, ...] = get_args(RejectionReasonCode)
SYSTEM_RECOMMENDATIONS = ("likely_owner", "needs_more_proof", "unlikely_owner", "manual_check")
CollectorIdType = Literal["aadhaar", "pan", "passport", "driving_licence", "voter_id", "other"]
COLLECTOR_ID_TYPES: tuple[CollectorIdType, ...] = get_args(CollectorIdType)
ANSWER_VERDICTS = ("correct", "partly_correct", "incorrect")
NOTIFICATION_CHANNELS = ("in_app", "email")
MESSAGE_TEMPLATES = (
    "match_found",
    "match_closed",
    "claim_update",
    "claim_reminder",
    "item_moved",
    "item_ready",
    "report_expiring",
    "report_expired",
)
DELIVERY_STATUSES = ("pending", "sent", "failed")
ACCESS_ACTIONS = ("viewed_photo", "viewed_hidden_details", "viewed_hidden_details_for_review")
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
    opening_hours: Mapped[dict[str, Any]] = mapped_column(_JSONB)
    location_note: Mapped[str]  # where the counter is inside the station
    map_url: Mapped[str | None]
    phone: Mapped[str]
    is_central_office: Mapped[bool] = mapped_column(server_default=false())


class StaffAccount(_Row, Base):
    """The supervisor comes from the seed script and creates the counter staff (section 14). The
    username is their email. Accounts older than that have a plain name."""

    __tablename__ = "staff_accounts"
    __table_args__ = (
        CheckConstraint(one_of("role", STAFF_ROLES), name="role"),
        # Counter staff belong to a counter and its operator. Supervisors cover every operator.
        CheckConstraint(
            "(role = 'counter_staff') = (transit_operator_id IS NOT NULL)",
            name="transit_operator_matches_role",
        ),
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
    # Their password was emailed to them. Until they choose their own, nothing else opens.
    must_change_password: Mapped[bool] = mapped_column(server_default=false())
    role: Mapped[str]
    transit_operator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("transit_operators.id")
    )
    service_counter_id: Mapped[uuid.UUID | None]
    is_active: Mapped[bool] = mapped_column(server_default=true())

    def covers(self, operator_id: InstrumentedAttribute[uuid.UUID]) -> ColumnElement[bool]:
        """Scopes a query to the staff member's own operator, or to all of them for a supervisor."""
        if self.role == "supervisor":
            return true()
        return operator_id == self.transit_operator_id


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
    deleted_at: Mapped[datetime | None]  # at the passenger's request: core/lostfound/accounts.py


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
    # The one photo staff chose to show passengers. use_alter: photos point back at their item.
    public_photo_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("found_item_photos.id", use_alter=True)
    )
    staff_note_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    vision_confidence: Mapped[dict[str, Any] | None] = mapped_column(_JSONB)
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
    specific_details: Mapped[dict[str, Any] | None] = mapped_column(_JSONB)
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
    anonymous_device_id: Mapped[str | None]  # sha256 of the device id cookie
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
    reviewed_by_staff_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("staff_accounts.id"))


class Claim(_Row, Base):
    """A claim on a found item, online or staff-assisted. Approval is the handover, so its
    details live here: the time is closed_at and the staff member is decided_by_staff_id."""

    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint(one_of("status", CLAIM_STATUSES), name="status"),
        CheckConstraint(
            one_of("rejection_reason_code", REJECTION_REASON_CODES), name="rejection_reason_code"
        ),
        CheckConstraint(
            one_of("system_recommendation", SYSTEM_RECOMMENDATIONS), name="system_recommendation"
        ),
        CheckConstraint(one_of("collector_id_type", COLLECTOR_ID_TYPES), name="collector_id_type"),
        # Online claims have a claimant; staff-assisted claims have only the staff member,
        # so they never show on anyone's /me or send messages.
        CheckConstraint(
            "(claimant_id IS NULL) <> (assisted_by_staff_id IS NULL)",
            name="claimant_or_assisting_staff",
        ),
        CheckConstraint(
            "walk_in_public_account_id IS NULL OR assisted_by_staff_id IS NOT NULL",
            name="walk_in_only_when_assisted",
        ),
        CheckConstraint(
            "(status = 'rejected') = (rejection_reason_code IS NOT NULL)",
            name="rejection_reason_when_rejected",
        ),
        CheckConstraint(
            "(status IN ('approved', 'rejected')) = (decided_by_staff_id IS NOT NULL)",
            name="decided_by_staff_when_decided",
        ),
        CheckConstraint(
            "(status = 'approved') = (proof_items_checked IS NOT NULL)",
            name="proof_checked_when_approved",
        ),
        # The purge can blank the collector details later, so only "null unless approved".
        CheckConstraint(
            "status = 'approved' OR (collector_name IS NULL AND collector_id_type IS NULL "
            "AND collector_id_last4 IS NULL)",
            name="collector_only_when_approved",
        ),
        # Never the full ID number.
        CheckConstraint("char_length(collector_id_last4) = 4", name="collector_id_last4_length"),
        CheckConstraint(
            f"({one_of('status', OPEN_CLAIM_STATUSES)}) = (closed_at IS NULL)",
            name="closed_at_when_final",
        ),
        # Target of the composite foreign key on claim_answers.
        UniqueConstraint("id", "found_item_id"),
        Index(
            "uq_claims_claimant_id_found_item_id_open",
            "claimant_id",
            "found_item_id",
            unique=True,
            postgresql_where=text(
                f"{one_of('status', OPEN_CLAIM_STATUSES)} AND assisted_by_staff_id IS NULL"
            ),
        ),
        Index(
            "uq_claims_found_item_id_approved",
            "found_item_id",
            unique=True,
            postgresql_where=text("status = 'approved'"),
        ),
    )

    found_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("found_items.id"))
    claimant_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("public_accounts.id"))
    assisted_by_staff_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("staff_accounts.id"))
    # Recorded only after the walk-in entered a code sent to that email. Never shows the claim.
    walk_in_public_account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("public_accounts.id")
    )
    lost_report_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lost_reports.id"))
    claim_code: Mapped[str] = mapped_column(unique=True)  # "C-K7Q-3MP", stored as CK7Q3MP
    nominated_collector_name: Mapped[str | None]
    proof_requested: Mapped[list[str] | None] = mapped_column(_JSONB)  # checklist keys only
    rejection_reason_code: Mapped[str | None]
    question_set_version: Mapped[int]
    status: Mapped[str]
    judging_failed_attempts: Mapped[int] = mapped_column(server_default=text("0"))
    answer_score: Mapped[float | None] = mapped_column(REAL)
    system_recommendation: Mapped[str | None]
    decided_by_staff_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("staff_accounts.id"))
    collector_name: Mapped[str | None]
    collector_id_type: Mapped[str | None]
    collector_id_last4: Mapped[str | None]
    proof_items_checked: Mapped[list[str] | None] = mapped_column(_JSONB)
    decision_reason: Mapped[str | None]  # not encrypted: the form warns against hidden details
    answers_submitted_at: Mapped[datetime | None]
    ready_for_collection_at: Mapped[datetime | None]  # expired_no_show counts from here
    closed_at: Mapped[datetime | None]  # attempt limits and flags count by this
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class ClaimAnswer(_Row, Base):
    """One answer per question per claim. Staff type the answers on an assisted claim."""

    __tablename__ = "claim_answers"
    __table_args__ = (
        CheckConstraint(one_of("answer_verdict", ANSWER_VERDICTS), name="answer_verdict"),
        CheckConstraint("NOT is_not_sure OR answer_encrypted IS NULL", name="not_sure_is_empty"),
        UniqueConstraint("claim_id", "verification_question_id"),
        # Together these keep the answer, its claim and its question on the same item.
        ForeignKeyConstraint(
            ["claim_id", "found_item_id"],
            ["claims.id", "claims.found_item_id"],
            name="fk_claim_answers_claim",
        ),
        ForeignKeyConstraint(
            ["verification_question_id", "found_item_id"],
            [
                "found_item_verification_questions.id",
                "found_item_verification_questions.found_item_id",
            ],
            name="fk_claim_answers_verification_question",
        ),
    )

    claim_id: Mapped[uuid.UUID]
    found_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("found_items.id"))
    verification_question_id: Mapped[uuid.UUID]
    answer_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)  # None for "Not sure"
    is_not_sure: Mapped[bool] = mapped_column(server_default=false())
    answer_verdict: Mapped[str | None]
    verdict_reason_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)


class Notification(_Row, Base):
    """One row per message per channel. Created with INSERT ... ON CONFLICT (dedupe_key,
    channel) DO NOTHING and sent only if the insert added a row, so no alert goes out twice."""

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(one_of("channel", NOTIFICATION_CHANNELS), name="channel"),
        CheckConstraint(one_of("message_template", MESSAGE_TEMPLATES), name="message_template"),
        CheckConstraint(one_of("delivery_status", DELIVERY_STATUSES), name="delivery_status"),
        CheckConstraint(
            "num_nonnulls(match_candidate_id, claim_id, lost_report_id) = 1",
            name="about_exactly_one_record",
        ),
        CheckConstraint("read_at IS NULL OR channel = 'in_app'", name="read_only_in_app"),
        UniqueConstraint("dedupe_key", "channel"),
    )

    public_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("public_accounts.id"))
    channel: Mapped[str]
    message_template: Mapped[str]
    template_data: Mapped[dict[str, Any]] = mapped_column(_JSONB)  # safe fields only
    match_candidate_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("match_candidates.id"))
    claim_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("claims.id"))
    lost_report_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lost_reports.id"))
    dedupe_key: Mapped[str]
    delivery_status: Mapped[str]
    failed_attempts: Mapped[int] = mapped_column(server_default=text("0"))
    last_error: Mapped[str | None]  # the error class only, never the server's message
    sent_at: Mapped[datetime | None]
    read_at: Mapped[datetime | None]


class AccessEvent(_Row, Base):
    """Staff looking at photos or hidden details. Append-only: a trigger refuses every change
    except blanking ip_address after recovery_access_ip_retention_days."""

    __tablename__ = "access_events"
    __table_args__ = (CheckConstraint(one_of("action", ACCESS_ACTIONS), name="action"),)

    staff_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("staff_accounts.id"))
    action: Mapped[str]
    found_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("found_items.id"))
    claim_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("claims.id"))
    ip_address: Mapped[str | None] = mapped_column(INET)
