"""Add the found item tables: items, photos, hidden details, questions and custody events.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # noqa: F401  (autogenerate writes Vector columns with this prefix)
import sqlalchemy as sa  # noqa: F401
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Autogenerate doesn't create standalone sequences.
    op.execute("CREATE SEQUENCE found_item_reference_seq")
    op.create_table(
        "found_items",
        sa.Column("reference_code", sa.Text(), nullable=False),
        sa.Column("category_slug", sa.Text(), nullable=True),
        sa.Column("colour", sa.Text(), nullable=True),
        sa.Column("brand", sa.Text(), nullable=True),
        sa.Column("public_summary", sa.Text(), nullable=True),
        sa.Column("found_location", sa.Text(), nullable=True),
        sa.Column(
            "handed_in_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("current_service_counter_id", sa.Uuid(), nullable=False),
        sa.Column("destination_service_counter_id", sa.Uuid(), nullable=True),
        sa.Column("transfer_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("shelf_location", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("status_reason", sa.Text(), nullable=True),
        sa.Column("disposal_method", sa.Text(), nullable=True),
        sa.Column("duplicate_of_found_item_id", sa.Uuid(), nullable=True),
        sa.Column(
            "latest_question_set_version", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("current_question_set_version", sa.Integer(), nullable=True),
        sa.Column("claims_paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claims_resumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("missing_from_shelf_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("staff_note_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("vision_confidence", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "has_redaction_warning", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "vision_failed_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "public_text",
            sa.Text(),
            sa.Computed(
                "replace(coalesce(category_slug, ''), '_', ' ') || ' ' || coalesce(colour, '') || ' ' || coalesce(brand, '') || ' ' || coalesce(found_location, '') || ' ' || coalesce(public_summary, '')",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column("public_embedding", pgvector.sqlalchemy.vector.VECTOR(dim=384), nullable=True),
        sa.Column(
            "public_text_tsv",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('simple', replace(coalesce(category_slug, ''), '_', ' ') || ' ' || coalesce(colour, '') || ' ' || coalesce(brand, '') || ' ' || coalesce(found_location, '') || ' ' || coalesce(public_summary, ''))",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column("embedding_model", sa.Text(), nullable=True),
        sa.Column("matched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "match_failed_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("reviewed_by_staff_id", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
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
            "(status = 'disposed') = (disposal_method IS NOT NULL)",
            name=op.f("ck_found_items_disposal_method_when_disposed"),
        ),
        sa.CheckConstraint(
            "(status = 'in_transit') = (destination_service_counter_id IS NOT NULL)",
            name=op.f("ck_found_items_destination_only_in_transit"),
        ),
        sa.CheckConstraint(
            "(status IN ('voided', 'disposed')) = (status_reason IS NOT NULL)",
            name=op.f("ck_found_items_status_reason_when_closed"),
        ),
        sa.CheckConstraint(
            "NOT (status = 'voided' AND reviewed_at IS NOT NULL) OR duplicate_of_found_item_id IS NOT NULL",
            name=op.f("ck_found_items_confirmed_void_names_survivor"),
        ),
        sa.CheckConstraint(
            "category_slug IN ('phone', 'wallet', 'bag', 'keys', 'id_document', 'laptop', 'bottle', 'umbrella', 'clothing', 'jewellery', 'other')",
            name=op.f("ck_found_items_category_slug"),
        ),
        sa.CheckConstraint(
            "disposal_method IN ('auction', 'donation', 'police', 'other')",
            name=op.f("ck_found_items_disposal_method"),
        ),
        sa.CheckConstraint(
            "missing_from_shelf_at IS NULL OR status IN ('held', 'unclaimed')",
            name=op.f("ck_found_items_missing_only_on_shelf"),
        ),
        sa.CheckConstraint(
            "status IN ('awaiting_description', 'awaiting_review', 'held', 'in_transit', 'unclaimed', 'returned_to_owner', 'disposed', 'voided')",
            name=op.f("ck_found_items_status"),
        ),
        sa.CheckConstraint(
            "status IN ('awaiting_description', 'awaiting_review', 'voided') OR (category_slug IS NOT NULL AND public_summary IS NOT NULL AND found_location IS NOT NULL AND reviewed_by_staff_id IS NOT NULL AND reviewed_at IS NOT NULL)",
            name=op.f("ck_found_items_confirmed_item_is_complete"),
        ),
        sa.CheckConstraint(
            "(destination_service_counter_id IS NULL) = (transfer_sent_at IS NULL)",
            name=op.f("ck_found_items_transfer_sent_at_with_destination"),
        ),
        sa.CheckConstraint(
            "destination_service_counter_id <> current_service_counter_id",
            name=op.f("ck_found_items_destination_is_another_counter"),
        ),
        sa.CheckConstraint(
            "duplicate_of_found_item_id <> id",
            name=op.f("ck_found_items_not_a_duplicate_of_itself"),
        ),
        sa.CheckConstraint(
            "handed_in_at = created_at", name=op.f("ck_found_items_handed_in_at_is_created_at")
        ),
        sa.ForeignKeyConstraint(
            ["current_service_counter_id"],
            ["service_counters.id"],
            name=op.f("fk_found_items_current_service_counter_id_service_counters"),
        ),
        sa.ForeignKeyConstraint(
            ["destination_service_counter_id"],
            ["service_counters.id"],
            name=op.f("fk_found_items_destination_service_counter_id_service_counters"),
        ),
        sa.ForeignKeyConstraint(
            ["duplicate_of_found_item_id"],
            ["found_items.id"],
            name=op.f("fk_found_items_duplicate_of_found_item_id_found_items"),
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_staff_id"],
            ["staff_accounts.id"],
            name=op.f("fk_found_items_reviewed_by_staff_id_staff_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_found_items")),
        sa.UniqueConstraint("reference_code", name=op.f("uq_found_items_reference_code")),
    )
    op.create_index(
        "ix_found_items_public_text_tsv",
        "found_items",
        ["public_text_tsv"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_table(
        "found_item_custody_events",
        sa.Column("found_item_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("from_service_counter_id", sa.Uuid(), nullable=True),
        sa.Column("to_service_counter_id", sa.Uuid(), nullable=True),
        sa.Column("recorded_by_staff_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "event_type IN ('handed_in', 'transfer_sent', 'transfer_received', 'transfer_cancelled', 'marked_unclaimed', 'marked_missing', 'marked_found', 'returned_to_owner', 'disposed', 'voided')",
            name=op.f("ck_found_item_custody_events_event_type"),
        ),
        sa.CheckConstraint(
            "recorded_by_staff_id IS NOT NULL OR event_type = 'marked_unclaimed'",
            name=op.f("ck_found_item_custody_events_recorded_by_staff"),
        ),
        sa.ForeignKeyConstraint(
            ["found_item_id"],
            ["found_items.id"],
            name=op.f("fk_found_item_custody_events_found_item_id_found_items"),
        ),
        sa.ForeignKeyConstraint(
            ["from_service_counter_id"],
            ["service_counters.id"],
            name="fk_found_item_custody_events_from_service_counter_id",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_staff_id"],
            ["staff_accounts.id"],
            name="fk_found_item_custody_events_recorded_by_staff_id",
        ),
        sa.ForeignKeyConstraint(
            ["to_service_counter_id"],
            ["service_counters.id"],
            name="fk_found_item_custody_events_to_service_counter_id",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_found_item_custody_events")),
    )
    # Custody events are the item's history: refuse any change or removal (section 5.7).
    op.execute(
        """
        CREATE FUNCTION refuse_custody_event_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'found_item_custody_events is append-only';
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON found_item_custody_events "
        "FOR EACH ROW EXECUTE FUNCTION refuse_custody_event_change()"
    )
    op.create_table(
        "found_item_hidden_details",
        sa.Column("found_item_id", sa.Uuid(), nullable=False),
        sa.Column("detail_kind", sa.Text(), nullable=False),
        sa.Column("value_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "detail_kind IN ('contents', 'marks', 'written_name', 'serial_number', 'id_number_last4', 'lock_screen', 'other')",
            name=op.f("ck_found_item_hidden_details_detail_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["found_item_id"],
            ["found_items.id"],
            name=op.f("fk_found_item_hidden_details_found_item_id_found_items"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_found_item_hidden_details")),
        sa.UniqueConstraint(
            "id", "found_item_id", name=op.f("uq_found_item_hidden_details_id_found_item_id")
        ),
    )
    op.create_table(
        "found_item_photos",
        sa.Column("found_item_id", sa.Uuid(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("upload_sha256", sa.Text(), nullable=False),
        sa.Column("delete_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["found_item_id"],
            ["found_items.id"],
            name=op.f("fk_found_item_photos_found_item_id_found_items"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_found_item_photos")),
    )
    op.create_index(
        op.f("ix_found_item_photos_upload_sha256"),
        "found_item_photos",
        ["upload_sha256"],
        unique=False,
    )
    op.create_table(
        "found_item_verification_questions",
        sa.Column("found_item_id", sa.Uuid(), nullable=False),
        sa.Column("question_set_version", sa.Integer(), nullable=False),
        sa.Column("hidden_detail_id", sa.Uuid(), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source IN ('generated', 'template')",
            name=op.f("ck_found_item_verification_questions_source"),
        ),
        sa.ForeignKeyConstraint(
            ["found_item_id"],
            ["found_items.id"],
            name=op.f("fk_found_item_verification_questions_found_item_id_found_items"),
        ),
        sa.ForeignKeyConstraint(
            ["hidden_detail_id", "found_item_id"],
            ["found_item_hidden_details.id", "found_item_hidden_details.found_item_id"],
            name="fk_found_item_verification_questions_hidden_detail",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_found_item_verification_questions")),
        sa.UniqueConstraint(
            "found_item_id",
            "question_set_version",
            "hidden_detail_id",
            name="uq_found_item_verification_questions_hidden_detail",
        ),
        sa.UniqueConstraint(
            "found_item_id",
            "question_set_version",
            "position",
            name="uq_found_item_verification_questions_position",
        ),
        sa.UniqueConstraint(
            "id",
            "found_item_id",
            name=op.f("uq_found_item_verification_questions_id_found_item_id"),
        ),
    )


def downgrade() -> None:
    op.drop_table("found_item_verification_questions")
    op.drop_index(op.f("ix_found_item_photos_upload_sha256"), table_name="found_item_photos")
    op.drop_table("found_item_photos")
    op.drop_table("found_item_hidden_details")
    op.drop_table("found_item_custody_events")
    op.execute("DROP FUNCTION refuse_custody_event_change()")
    op.drop_index(
        "ix_found_items_public_text_tsv", table_name="found_items", postgresql_using="gin"
    )
    op.drop_table("found_items")
    op.execute("DROP SEQUENCE found_item_reference_seq")
