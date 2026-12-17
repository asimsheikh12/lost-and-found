"""Claim deadlines (CAPSTONE_ARCHITECTURE.md section 5.10): a claim left unanswered closes as
expired_unanswered, and one nobody came to collect closes as expired_no_show. Both count as an
attempt. The claim page shows the same deadlines this job applies.

shortcut: no claim_reminder a few days before each deadline yet (milestone 4, with report
expiry).
"""

from datetime import datetime, timedelta

from sqlalchemy import exists, func, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.db.models import Claim, FoundItem
from core.lostfound import limits, messages


def _answer_days() -> timedelta:
    return timedelta(days=get_settings().recovery_claim_answer_days)


def _collect_days() -> timedelta:
    return timedelta(days=get_settings().recovery_claim_collect_days)


def answer_by(claim: Claim) -> datetime | None:
    return claim.created_at + _answer_days() if claim.status == "awaiting_answers" else None


def collect_by(claim: Claim, item: FoundItem) -> datetime | None:
    """None while the claimant can't collect: not decided-on yet, in transit or missing."""
    if (
        claim.status != "awaiting_staff_decision"
        or claim.ready_for_collection_at is None
        or item.status not in ("held", "unclaimed")
        or item.missing_from_shelf_at is not None
    ):
        return None
    return claim.ready_for_collection_at + _collect_days()


async def expire_claims(session: AsyncSession) -> int:
    """Closes every claim past its deadline, applies the flag rule and tells each claimant.
    Returns how many closed. Each UPDATE only matches claims still in the status it expects, so a
    claim staff decided a moment earlier is left alone."""
    collectable = exists().where(
        FoundItem.id == Claim.found_item_id,
        FoundItem.status.in_(("held", "unclaimed")),  # in transit: they couldn't collect it
        FoundItem.missing_from_shelf_at.is_(None),  # staff lost it: not the claimant's fault
    )
    closed: list[Claim] = []
    for to_status, from_status, due in (
        ("expired_unanswered", "awaiting_answers", Claim.created_at <= func.now() - _answer_days()),
        (
            "expired_no_show",
            "awaiting_staff_decision",
            (Claim.ready_for_collection_at <= func.now() - _collect_days()) & collectable,
        ),
    ):
        closed += await session.scalars(
            update(Claim)
            .where(Claim.status == from_status, due)
            .values(status=to_status, closed_at=func.now(), nominated_collector_name=None)
            .returning(Claim),
            execution_options={"synchronize_session": False},
        )
    for claim in closed:
        await limits.after_close(session, claim)
        await messages.claim_changed(session, claim.id)
    return len(closed)
