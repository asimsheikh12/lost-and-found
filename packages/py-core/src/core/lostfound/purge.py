"""Deletes or blanks personal data once its time is up (CAPSTONE_ARCHITECTURE.md section 16).

Rows that other rows point to stay, with the personal parts set to null. Every rule goes by age,
so a night the job missed is caught up on the next run.
"""

import logging
from datetime import datetime
from typing import cast

from sqlalchemy import ColumnElement, CursorResult, column, delete, func, or_, select, table, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from core.config import get_settings
from core.db.models import (
    DRAFT_STATUSES,
    AccessEvent,
    AssistantConversation,
    Claim,
    ClaimAnswer,
    FoundItem,
    FoundItemHiddenDetail,
    FoundItemPhoto,
    LostReport,
    MatchCandidate,
    Notification,
    ServiceCounter,
    TransitOperator,
)
from core.lostfound.photos import delete_photo

log = logging.getLogger(__name__)

# LangGraph's own tables, where a chat's messages and draft are. Deleting from them here, not
# through its checkpointer, keeps a chat and its messages in one transaction.
_CHAT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")
# What a passenger wrote in a report. Its code, dates and status stay for the counters' records.
REPORT_TEXT = dict.fromkeys(
    ("original_text", "english_text", "specific_details", "search_text", "embedding")
)


def _older_than(
    when: InstrumentedAttribute[datetime] | InstrumentedAttribute[datetime | None],
    days: int | ColumnElement[int],
) -> ColumnElement[bool]:
    return when <= func.now() - func.make_interval(0, 0, 0, days)


async def purge_expired_personal_data(session: AsyncSession) -> dict[str, int]:
    """Runs every rule and returns how many rows each one changed."""
    s = get_settings()
    operator_keeps = (
        select(TransitOperator.collector_data_retention_days)
        .join(ServiceCounter, ServiceCounter.transit_operator_id == TransitOperator.id)
        .join(FoundItem, FoundItem.current_service_counter_id == ServiceCounter.id)
        .where(FoundItem.id == Claim.found_item_id)
        .correlate(Claim)
        .scalar_subquery()
    )
    rules = {
        # The reason staff gave goes here, not with the photos: an ID document's photos go after
        # 7 days, and supervisors review handovers for 30.
        "claims": update(Claim)
        .where(
            or_(Claim.collector_name.is_not(None), Claim.decision_reason.is_not(None)),
            _older_than(Claim.closed_at, operator_keeps),
        )
        .values(
            collector_name=None,
            collector_id_type=None,
            collector_id_last4=None,
            decision_reason=None,
        ),
        "reports": update(LostReport)
        .where(
            LostReport.original_text.is_not(None),
            # closed_at is null until a report closes, so an open one never matches
            _older_than(LostReport.closed_at, s.recovery_closed_report_retention_days),
        )
        .values(REPORT_TEXT),
        "staff notes": update(FoundItem)
        .where(
            FoundItem.staff_note_encrypted.is_not(None),
            FoundItem.status.in_(DRAFT_STATUSES),
            _older_than(FoundItem.created_at, s.recovery_unconfirmed_note_days),
        )
        .values(staff_note_encrypted=None),
        "notifications": delete(Notification).where(
            _older_than(Notification.created_at, s.recovery_notification_retention_days)
        ),
        "ip addresses": update(AccessEvent)
        .where(
            AccessEvent.ip_address.is_not(None),
            _older_than(AccessEvent.created_at, s.recovery_access_ip_retention_days),
        )
        .values(ip_address=None),
    }
    no_sync = {"synchronize_session": False}
    counts = {
        name: cast(CursorResult, await session.execute(rule, execution_options=no_sync)).rowcount
        for name, rule in rules.items()
    }
    counts["chats"] = await delete_chats(
        session,
        _older_than(AssistantConversation.last_message_at, s.recovery_assistant_retention_days),
    )
    counts["photos"] = await _delete_photos(session)
    return counts


async def delete_chats(session: AsyncSession, which: ColumnElement[bool]) -> int:
    """The assistant conversations `which` picks, with their messages and drafts."""
    chats = await session.scalars(
        delete(AssistantConversation).where(which).returning(AssistantConversation.id),
        execution_options={"synchronize_session": False},
    )
    thread_ids = [str(chat) for chat in chats]
    for name in _CHAT_TABLES:
        messages = table(name, column("thread_id"))
        await session.execute(delete(messages).where(messages.c.thread_id.in_(thread_ids)))
    return len(thread_ids)


async def _delete_photos(session: AsyncSession) -> int:
    """The photos of items that left long enough ago, and every secret about those items: hidden
    details, claim answers, and the reasons the model gave, which may repeat them."""
    due = (
        await session.scalars(select(FoundItemPhoto).where(FoundItemPhoto.delete_at <= func.now()))
    ).all()
    items = {photo.found_item_id for photo in due}
    for model, blanked in (
        (FoundItemHiddenDetail, {"value_encrypted": None}),
        (ClaimAnswer, {"answer_encrypted": None, "verdict_reason_encrypted": None}),
        (MatchCandidate, {"model_reason_encrypted": None}),
    ):
        await session.execute(
            update(model).where(model.found_item_id.in_(items)).values(blanked),
            execution_options={"synchronize_session": False},
        )
    deleted = 0
    for photo in due:
        try:
            await delete_photo(photo.storage_key)
        except OSError as e:  # the row stays, so the next run tries again
            log.error("photo %s not deleted: %s", photo.id, type(e).__name__)
            continue
        await session.delete(photo)
        deleted += 1
    return deleted
