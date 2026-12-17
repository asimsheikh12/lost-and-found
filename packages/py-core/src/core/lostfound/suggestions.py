"""Suggested matches (flow 6.7): pairs the model wasn't sure about, for staff to confirm or
dismiss, and the reporter's "This isn't mine"."""

import uuid
from typing import Any

from sqlalchemy import ColumnElement, Select, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.crypto import decrypt
from core.db.models import FoundItem, LostReport, MatchCandidate, PublicAccount, StaffAccount
from core.lostfound.matching import tell_reporter
from core.lostfound.search import searchable

SUGGESTIONS_SHOWN = 100


def _waiting(visible: ColumnElement[bool]) -> Select:
    """Pairs to check on items that can be collected now: an alert about a missing or overdue
    item would send the passenger to a counter that doesn't have it."""
    return (
        select(MatchCandidate, FoundItem, LostReport)
        .join(FoundItem, FoundItem.id == MatchCandidate.found_item_id)
        .join(LostReport, LostReport.id == MatchCandidate.lost_report_id)
        .where(MatchCandidate.status == "awaiting_staff_check", visible, searchable())
    )


async def count(session: AsyncSession, visible: ColumnElement[bool]) -> int:
    query = _waiting(visible).with_only_columns(func.count())
    return await session.scalar(query) or 0


async def suggestions(session: AsyncSession, visible: ColumnElement[bool]) -> list[dict[str, Any]]:
    """The likeliest pairs first. Says nothing about who sent the report."""
    rows = await session.execute(
        _waiting(visible)
        .order_by(MatchCandidate.fused_score.desc(), MatchCandidate.created_at)
        .limit(SUGGESTIONS_SHOWN)
    )
    return [
        {
            "id": pair.id,
            "reference_code": item.reference_code,
            "summary": item.public_summary,
            "shelf_location": item.shelf_location,
            "found_location": item.found_location,
            "handed_in_at": item.handed_in_at,
            "report_text": report.original_text,
            "report_english_text": report.english_text,
            "lost_on": report.lost_on,
            "lost_location": report.lost_location,
            "reported_after_hand_in": report.created_at >= item.handed_in_at,
            "reason": decrypt(pair.model_reason_encrypted) if pair.model_reason_encrypted else None,
        }
        for pair, item, report in rows
    ]


async def decide(
    session: AsyncSession,
    candidate_id: uuid.UUID,
    visible: ColumnElement[bool],
    staff: StaffAccount,
    *,
    is_match: bool,
) -> None:
    """Releases the pair and tells the reporter, or dismisses it. Either way it's never suggested
    again. Raises LookupError if it isn't waiting at the staff member's counters any more."""
    waiting = _waiting(visible).with_only_columns(MatchCandidate.id)
    decided = await session.scalar(
        update(MatchCandidate)
        .where(
            MatchCandidate.id == candidate_id,
            MatchCandidate.id.in_(waiting),
            # checked again on the locked row, so a pair that just closed can't send an alert
            MatchCandidate.status == "awaiting_staff_check",
        )
        .values(
            status="released_to_reporter" if is_match else "dismissed_by_staff",
            reviewed_by_staff_id=staff.id,
        )
        .returning(MatchCandidate.id)
    )
    if decided is None:
        raise LookupError(candidate_id)
    if is_match:
        await tell_reporter(session, candidate_id)


async def not_mine(session: AsyncSession, reference_code: str, reporter: PublicAccount) -> None:
    """The reporter says the item isn't theirs, for every report of theirs it was matched with.
    Final, and the reports stay open. Raises LookupError without a released match."""
    dismissed = await session.scalars(
        update(MatchCandidate)
        .where(
            MatchCandidate.found_item_id == FoundItem.id,
            FoundItem.reference_code == reference_code,
            MatchCandidate.lost_report_id == LostReport.id,
            LostReport.reporter_id == reporter.id,
            MatchCandidate.status == "released_to_reporter",
        )
        .values(status="dismissed_by_reporter")
        .returning(MatchCandidate.id)
    )
    if not dismissed.all():
        raise LookupError(reference_code)
