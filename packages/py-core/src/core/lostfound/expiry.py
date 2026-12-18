"""Claim deadlines (CAPSTONE_ARCHITECTURE.md section 5.10): a claim left unanswered closes as
expired_unanswered, and one nobody came to collect closes as expired_no_show. Both count as an
attempt. The claim page shows the same deadlines this job applies, and a reminder goes out a few
days before each.
"""

from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.db.models import Claim, FoundItem
from core.lostfound import limits, messages
from core.lostfound.codes import show_code
from core.lostfound.hours import IST
from core.notify.alerts import notify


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


def _collectable() -> ColumnElement[bool]:
    return (
        exists()
        .where(
            FoundItem.id == Claim.found_item_id,
            FoundItem.status.in_(("held", "unclaimed")),  # in transit: they couldn't collect it
            FoundItem.missing_from_shelf_at.is_(None),  # staff lost it: not the claimant's fault
        )
        .correlate(Claim)  # only Claim, so it also works in a query that reads FoundItem
    )


async def expire_claims(session: AsyncSession) -> int:
    """Closes every claim past its deadline, applies the flag rule and tells each claimant.
    Returns how many closed. Each UPDATE only matches claims still in the status it expects, so a
    claim staff decided a moment earlier is left alone."""
    closed: list[Claim] = []
    for to_status, from_status, due in (
        ("expired_unanswered", "awaiting_answers", Claim.created_at <= func.now() - _answer_days()),
        (
            "expired_no_show",
            "awaiting_staff_decision",
            (Claim.ready_for_collection_at <= func.now() - _collect_days()) & _collectable(),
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


async def remind_claimants(session: AsyncSession) -> None:
    """Reminds online claimants once per deadline. Runs after expire_claims, so every claim left
    is still before its deadline. A collection clock that restarted gets its own reminder."""
    settings = get_settings()
    to_answer = func.now() - timedelta(days=settings.recovery_claim_answer_reminder_day)
    to_collect = func.now() - timedelta(days=settings.recovery_claim_collect_reminder_day)
    rows = await session.execute(
        select(Claim, FoundItem)
        .join(FoundItem, FoundItem.id == Claim.found_item_id)
        .where(
            Claim.claimant_id.is_not(None),
            ((Claim.status == "awaiting_answers") & (Claim.created_at <= to_answer))
            | (
                (Claim.status == "awaiting_staff_decision")
                & (Claim.ready_for_collection_at <= to_collect)
                & _collectable()
            ),
        )
        .execution_options(populate_existing=True)  # expire_claims may have loaded them already
    )
    for claim, item in rows.all():
        assert claim.claimant_id is not None  # the query skips claims whose account is deleted
        if deadline := answer_by(claim):
            about, key = "answer", f"claim_reminder:answer:{claim.id}"
        else:
            deadline, about = collect_by(claim, item), "collect"
            # the query only returns claims ready to collect, so both are set
            assert deadline is not None and claim.ready_for_collection_at is not None
            key = (
                f"claim_reminder:collect:{claim.id}:{claim.ready_for_collection_at.timestamp():.0f}"
            )
        await notify(
            session,
            claim.claimant_id,
            "claim_reminder",
            {
                "claim_id": str(claim.id),
                "claim_code": show_code(claim.claim_code),
                "summary": item.public_summary,
                "about": about,
                "by": f"{deadline.astimezone(IST):%-d %B}",
            },
            dedupe_key=key,
            claim_id=claim.id,
        )
