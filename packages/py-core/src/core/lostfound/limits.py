"""Claim limits (CAPSTONE_ARCHITECTURE.md section 16): attempts per account per item, the claims
pause on an item, and the review flag on an account. Each rule lives only here."""

import uuid
from datetime import timedelta

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.db.models import Claim, FoundItem, PublicAccount

# Closed claims that cost the claimant an attempt. closed_item_unavailable and approved don't.
FAILED = ("rejected", "withdrawn", "expired_unanswered", "expired_no_show")


async def attempts_used_up(
    session: AsyncSession, account_id: uuid.UUID, item_id: uuid.UUID
) -> bool:
    """The account's online claims on this item that failed reached the limit."""
    used = await session.scalar(
        select(func.count()).where(
            Claim.claimant_id == account_id,
            Claim.found_item_id == item_id,
            Claim.status.in_(FAILED),
        )
    )
    return (used or 0) >= get_settings().recovery_max_attempts_per_item


async def pause_if_due(session: AsyncSession, item: FoundItem) -> None:
    """Pauses online claims once the item's pause count (section 5.3) reaches the limit. `item`
    must be locked, so two answers arriving at once can't both see a count one short."""
    if item.claims_paused_at is not None:
        return
    answered = select(func.count()).where(
        Claim.found_item_id == item.id,
        Claim.assisted_by_staff_id.is_(None),
        Claim.answers_submitted_at.is_not(None),
    )
    if item.claims_resumed_at is not None:
        answered = answered.where(Claim.answers_submitted_at > item.claims_resumed_at)
    if (await session.scalar(answered) or 0) >= get_settings().recovery_claims_before_pause:
        item.claims_paused_at = func.now()
        await session.flush()


async def resume_claims(session: AsyncSession, item: FoundItem) -> bool:
    """A supervisor lifts a pause. Only answers after this count towards the next one. False if
    the item wasn't paused. `item` must be locked."""
    if item.claims_paused_at is None:
        return False
    item.claims_paused_at = None
    item.claims_resumed_at = func.now()
    await session.flush()
    return True


async def after_close(session: AsyncSession, claim: Claim) -> None:
    """Every path that closes a claim as failed calls this once the claim is flushed. Online
    claims count for their claimant; an assisted claim counts only when rejected, for the
    walk-in account recorded on it."""
    if claim.status not in FAILED:
        return
    account_id = claim.claimant_id
    if account_id is None and claim.status == "rejected":
        account_id = claim.walk_in_public_account_id
    if account_id is not None:
        await _flag_if_due(session, account_id)


async def _flag_if_due(session: AsyncSession, account_id: uuid.UUID) -> None:
    # The row lock makes two closes at once count one after the other, so neither misses the
    # other's claim and the flag can't be skipped. key_share lets messages to the account through:
    # a full lock could deadlock with a handover that's telling the same people.
    account = await session.scalar(
        select(PublicAccount).where(PublicAccount.id == account_id).with_for_update(key_share=True)
    )
    if account is None or account.is_flagged_for_review:
        return
    failed = (
        select(func.count(Claim.found_item_id.distinct()))
        .where(
            ((Claim.claimant_id == account_id) & Claim.status.in_(FAILED))
            | (
                (Claim.walk_in_public_account_id == account_id)
                & Claim.assisted_by_staff_id.is_not(None)
                & (Claim.status == "rejected")
            )
        )
        .where(Claim.closed_at > func.now() - timedelta(days=7))
    )
    if account.flag_cleared_at is not None:
        failed = failed.where(Claim.closed_at > account.flag_cleared_at)
    if (await session.scalar(failed) or 0) >= get_settings().recovery_flag_claims_in_7_days:
        account.is_flagged_for_review = True
        await session.flush()


async def clear_flag(
    session: AsyncSession, account_id: uuid.UUID, visible_item: ColumnElement[bool]
) -> bool:
    """A supervisor clears a flag after review. Only claims closed after this count towards a new
    one. False unless the account is flagged and has a claim on an item `visible_item` allows:
    a supervisor only acts on accounts their operator has seen."""
    seen_here = (
        select(Claim.id)
        .join(FoundItem, FoundItem.id == Claim.found_item_id)
        .where(
            (Claim.claimant_id == account_id) | (Claim.walk_in_public_account_id == account_id),
            visible_item,
        )
        .exists()
    )
    account = await session.scalar(
        select(PublicAccount)
        .where(PublicAccount.id == account_id, PublicAccount.is_flagged_for_review, seen_here)
        .with_for_update()
    )
    if account is None:
        return False
    account.is_flagged_for_review = False
    account.flag_cleared_at = func.now()
    await session.flush()
    return True
