"""Add the claim, notification and access tables: claims, claim answers, notifications, access events.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # noqa: F401  (autogenerate writes Vector columns with this prefix)
import sqlalchemy as sa  # noqa: F401
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "claims",
        sa.Column("found_item_id", sa.Uuid(), nullable=False),
        sa.Column("claimant_id", sa.Uuid(), nullable=True),
        sa.Column("assisted_by_staff_id", sa.Uuid(), nullable=True),
        sa.Column("walk_in_public_account_id", sa.Uuid(), nullable=True),
        sa.Column("lost_report_id", sa.Uuid(), nullable=True),
        sa.Column("claim_code", sa.Text(), nullable=False),
        sa.Column("nominated_collector_name", sa.Text(), nullable=True),
        sa.Column("proof_requested", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("rejection_reason_code", sa.Text(), nullable=True),
        sa.Column("question_set_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "judging_failed_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("answer_score", sa.REAL(), nullable=True),
        sa.Column("system_recommendation", sa.Text(), nullable=True),
        sa.Column("decided_by_staff_id", sa.Uuid(), nullable=True),
        sa.Column("collector_name", sa.Text(), nullable=True),
        sa.Column("collector_id_type", sa.Text(), nullable=True),
        sa.Column("collector_id_last4", sa.Text(), nullable=True),
        sa.Column("proof_items_checked", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("answers_submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ready_for_collection_at", sa.DateTime(timezone=True), nullable=True),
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
            "(status = 'approved') = (proof_items_checked IS NOT NULL)",
            name=op.f("ck_claims_proof_checked_when_approved"),
        ),
        sa.CheckConstraint(
            "(status = 'rejected') = (rejection_reason_code IS NOT NULL)",
            name=op.f("ck_claims_rejection_reason_when_rejected"),
        ),
        sa.CheckConstraint(
            "(status IN ('approved', 'rejected')) = (decided_by_staff_id IS NOT NULL)",
            name=op.f("ck_claims_decided_by_staff_when_decided"),
        ),
        sa.CheckConstraint(
            "(status IN ('awaiting_answers', 'judging_answers', 'awaiting_staff_decision')) = (closed_at IS NULL)",
            name=op.f("ck_claims_closed_at_when_final"),
        ),
        sa.CheckConstraint(
            "collector_id_type IN ('aadhaar', 'pan', 'passport', 'driving_licence', 'voter_id', 'other')",
            name=op.f("ck_claims_collector_id_type"),
        ),
        sa.CheckConstraint(
            "rejection_reason_code IN ('proof_did_not_match', 'no_photo_id', 'could_not_confirm_owner')",
            name=op.f("ck_claims_rejection_reason_code"),
        ),
        sa.CheckConstraint(
            "status = 'approved' OR (collector_name IS NULL AND collector_id_type IS NULL AND collector_id_last4 IS NULL)",
            name=op.f("ck_claims_collector_only_when_approved"),
        ),
        sa.CheckConstraint(
            "status IN ('awaiting_answers', 'judging_answers', 'awaiting_staff_decision', 'approved', 'rejected', 'withdrawn', 'expired_unanswered', 'expired_no_show', 'closed_item_unavailable')",
            name=op.f("ck_claims_status"),
        ),
        sa.CheckConstraint(
            "system_recommendation IN ('likely_owner', 'needs_more_proof', 'unlikely_owner', 'manual_check')",
            name=op.f("ck_claims_system_recommendation"),
        ),
        sa.CheckConstraint(
            "(claimant_id IS NULL) <> (assisted_by_staff_id IS NULL)",
            name=op.f("ck_claims_claimant_or_assisting_staff"),
        ),
        sa.CheckConstraint(
            "char_length(collector_id_last4) = 4", name=op.f("ck_claims_collector_id_last4_length")
        ),
        sa.CheckConstraint(
            "walk_in_public_account_id IS NULL OR assisted_by_staff_id IS NOT NULL",
            name=op.f("ck_claims_walk_in_only_when_assisted"),
        ),
        sa.ForeignKeyConstraint(
            ["assisted_by_staff_id"],
            ["staff_accounts.id"],
            name=op.f("fk_claims_assisted_by_staff_id_staff_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["claimant_id"],
            ["public_accounts.id"],
            name=op.f("fk_claims_claimant_id_public_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["decided_by_staff_id"],
            ["staff_accounts.id"],
            name=op.f("fk_claims_decided_by_staff_id_staff_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["found_item_id"], ["found_items.id"], name=op.f("fk_claims_found_item_id_found_items")
        ),
        sa.ForeignKeyConstraint(
            ["lost_report_id"],
            ["lost_reports.id"],
            name=op.f("fk_claims_lost_report_id_lost_reports"),
        ),
        sa.ForeignKeyConstraint(
            ["walk_in_public_account_id"],
            ["public_accounts.id"],
            name=op.f("fk_claims_walk_in_public_account_id_public_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claims")),
        sa.UniqueConstraint("claim_code", name=op.f("uq_claims_claim_code")),
        sa.UniqueConstraint("id", "found_item_id", name=op.f("uq_claims_id_found_item_id")),
    )
    op.create_index(
        "uq_claims_claimant_id_found_item_id_open",
        "claims",
        ["claimant_id", "found_item_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('awaiting_answers', 'judging_answers', 'awaiting_staff_decision') AND assisted_by_staff_id IS NULL"
        ),
    )
    op.create_index(
        "uq_claims_found_item_id_approved",
        "claims",
        ["found_item_id"],
        unique=True,
        postgresql_where=sa.text("status = 'approved'"),
    )
    op.create_table(
        "access_events",
        sa.Column("staff_account_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("found_item_id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=True),
        sa.Column("ip_address", postgresql.INET(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('viewed_photo', 'viewed_hidden_details', 'viewed_hidden_details_for_review')",
            name=op.f("ck_access_events_action"),
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"], ["claims.id"], name=op.f("fk_access_events_claim_id_claims")
        ),
        sa.ForeignKeyConstraint(
            ["found_item_id"],
            ["found_items.id"],
            name=op.f("fk_access_events_found_item_id_found_items"),
        ),
        sa.ForeignKeyConstraint(
            ["staff_account_id"],
            ["staff_accounts.id"],
            name=op.f("fk_access_events_staff_account_id_staff_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_events")),
    )
    op.create_table(
        "notifications",
        sa.Column("public_account_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("message_template", sa.Text(), nullable=False),
        sa.Column("template_data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("match_candidate_id", sa.Uuid(), nullable=True),
        sa.Column("claim_id", sa.Uuid(), nullable=True),
        sa.Column("lost_report_id", sa.Uuid(), nullable=True),
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.Column("delivery_status", sa.Text(), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("channel IN ('in_app', 'email')", name=op.f("ck_notifications_channel")),
        sa.CheckConstraint(
            "delivery_status IN ('pending', 'sent', 'failed')",
            name=op.f("ck_notifications_delivery_status"),
        ),
        sa.CheckConstraint(
            "message_template IN ('match_found', 'match_closed', 'claim_update', 'claim_reminder', 'item_moved', 'item_ready', 'report_expiring', 'report_expired')",
            name=op.f("ck_notifications_message_template"),
        ),
        sa.CheckConstraint(
            "read_at IS NULL OR channel = 'in_app'", name=op.f("ck_notifications_read_only_in_app")
        ),
        sa.CheckConstraint(
            "num_nonnulls(match_candidate_id, claim_id, lost_report_id) = 1",
            name=op.f("ck_notifications_about_exactly_one_record"),
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"], ["claims.id"], name=op.f("fk_notifications_claim_id_claims")
        ),
        sa.ForeignKeyConstraint(
            ["lost_report_id"],
            ["lost_reports.id"],
            name=op.f("fk_notifications_lost_report_id_lost_reports"),
        ),
        sa.ForeignKeyConstraint(
            ["match_candidate_id"],
            ["match_candidates.id"],
            name=op.f("fk_notifications_match_candidate_id_match_candidates"),
        ),
        sa.ForeignKeyConstraint(
            ["public_account_id"],
            ["public_accounts.id"],
            name=op.f("fk_notifications_public_account_id_public_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
        sa.UniqueConstraint(
            "dedupe_key", "channel", name=op.f("uq_notifications_dedupe_key_channel")
        ),
    )
    op.create_table(
        "claim_answers",
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("found_item_id", sa.Uuid(), nullable=False),
        sa.Column("verification_question_id", sa.Uuid(), nullable=False),
        sa.Column("answer_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("is_not_sure", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("answer_verdict", sa.Text(), nullable=True),
        sa.Column("verdict_reason_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "answer_verdict IN ('correct', 'partly_correct', 'incorrect')",
            name=op.f("ck_claim_answers_answer_verdict"),
        ),
        sa.CheckConstraint(
            "NOT is_not_sure OR answer_encrypted IS NULL",
            name=op.f("ck_claim_answers_not_sure_is_empty"),
        ),
        sa.ForeignKeyConstraint(
            ["claim_id", "found_item_id"],
            ["claims.id", "claims.found_item_id"],
            name="fk_claim_answers_claim",
        ),
        sa.ForeignKeyConstraint(
            ["found_item_id"],
            ["found_items.id"],
            name=op.f("fk_claim_answers_found_item_id_found_items"),
        ),
        sa.ForeignKeyConstraint(
            ["verification_question_id", "found_item_id"],
            [
                "found_item_verification_questions.id",
                "found_item_verification_questions.found_item_id",
            ],
            name="fk_claim_answers_verification_question",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claim_answers")),
        sa.UniqueConstraint(
            "claim_id",
            "verification_question_id",
            name=op.f("uq_claim_answers_claim_id_verification_question_id"),
        ),
    )

    # Access events are the audit of staff views: the only change allowed is blanking the IP
    # address after recovery_access_ip_retention_days (section 16).
    op.execute(
        """
        CREATE FUNCTION refuse_access_event_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'UPDATE' AND NEW.ip_address IS NULL
               AND to_jsonb(NEW) - 'ip_address' = to_jsonb(OLD) - 'ip_address' THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'access_events is append-only, except blanking ip_address';
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON access_events "
        "FOR EACH ROW EXECUTE FUNCTION refuse_access_event_change()"
    )


def downgrade() -> None:
    op.drop_table("claim_answers")
    op.drop_table("notifications")
    op.drop_table("access_events")
    op.execute("DROP FUNCTION refuse_access_event_change()")
    op.drop_index(
        "uq_claims_found_item_id_approved",
        table_name="claims",
        postgresql_where=sa.text("status = 'approved'"),
    )
    op.drop_index(
        "uq_claims_claimant_id_found_item_id_open",
        table_name="claims",
        postgresql_where=sa.text(
            "status IN ('awaiting_answers', 'judging_answers', 'awaiting_staff_decision') AND assisted_by_staff_id IS NULL"
        ),
    )
    op.drop_table("claims")
