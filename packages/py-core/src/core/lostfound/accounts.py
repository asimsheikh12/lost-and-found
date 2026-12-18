"""Deleting a passenger's account when they ask (CAPSTONE_ARCHITECTURE.md section 16).

Claims, reports and alerts point to the account, so its row stays. Its email is replaced, which
signs it out everywhere and frees the address, and everything the passenger wrote goes.
"""

import uuid

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.db.models import (
    OPEN_CLAIM_STATUSES,
    AssistantConversation,
    Claim,
    LostReport,
    Notification,
    PublicAccount,
)
from core.lostfound import purge, reports


class ClaimStillOpen(Exception):
    """Staff may be about to hand the item over, so the claim must close first."""


async def delete_account(session: AsyncSession, account_id: uuid.UUID) -> None:
    """Withdraws open reports and erases their text, alerts and chats. Does nothing for an
    account already deleted. Raises ClaimStillOpen while a claim of theirs is open."""
    account = await session.scalar(
        select(PublicAccount)
        .where(PublicAccount.id == account_id, PublicAccount.deleted_at.is_(None))
        .with_for_update()
    )
    if account is None:
        return
    open_claim = await session.scalar(
        select(Claim.id)
        .where(
            (Claim.claimant_id == account_id) | (Claim.walk_in_public_account_id == account_id),
            Claim.status.in_(OPEN_CLAIM_STATUSES),
        )
        .limit(1)
    )
    if open_claim is not None:
        raise ClaimStillOpen
    theirs = LostReport.reporter_id == account_id
    for report_id in await session.scalars(
        select(LostReport.id).where(theirs, LostReport.status.in_(reports.ACTIVE))
    ):
        await reports.withdraw_report(session, report_id, theirs)
    await session.execute(update(LostReport).where(theirs).values(purge.REPORT_TEXT))
    await session.execute(delete(Notification).where(Notification.public_account_id == account_id))
    await purge.delete_chats(session, AssistantConversation.public_account_id == account_id)
    account.email = f"deleted-{account.id}"  # no @, so nobody can sign in with it
    account.is_email_verified = False
    account.deleted_at = func.now()
    await session.flush()
