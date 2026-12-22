"""The staff inventory and item page (section 18): live items on a counter, and one item with its
open claims. Staff see an item at the counter it's on or travelling to (`collect_at`)."""

from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from core.db.models import (
    OPEN_CLAIM_STATUSES,
    Claim,
    FoundItem,
    FoundItemPhoto,
    PublicAccount,
    ServiceCounter,
)
from core.lostfound.categories import CATEGORIES
from core.lostfound.codes import mask_email, show_code
from core.lostfound.transfers import is_overdue

LIVE_STATUSES = ("held", "unclaimed", "in_transit")
INVENTORY_LIMIT = 200

_here = aliased(ServiceCounter)
_going = aliased(ServiceCounter)


async def inventory(
    session: AsyncSession, visible: ColumnElement[bool], now: datetime
) -> list[dict[str, Any]]:
    """Live items, missing ones first, then newest.

    shortcut: the newest INVENTORY_LIMIT only, with no filters; add status and age filters when a
    counter holds more than that.
    """
    open_claims = (
        select(func.count())
        .where(Claim.found_item_id == FoundItem.id, Claim.status.in_(OPEN_CLAIM_STATUSES))
        .scalar_subquery()
    )
    rows = await session.execute(
        select(FoundItem, open_claims)
        .where(visible, FoundItem.status.in_(LIVE_STATUSES))
        .order_by(FoundItem.missing_from_shelf_at.is_(None), FoundItem.handed_in_at.desc())
        .limit(INVENTORY_LIMIT)
    )
    return [
        {
            "reference_code": item.reference_code,
            "summary": item.public_summary,
            "status": item.status,
            "shelf_location": item.shelf_location,
            "handed_in_at": item.handed_in_at,
            "missing": item.missing_from_shelf_at is not None,
            "overdue": is_overdue(item.transfer_sent_at, now),
            "open_claims": count,
        }
        for item, count in rows
    ]


async def staff_item(
    session: AsyncSession, reference_code: str, visible: ColumnElement[bool], now: datetime
) -> dict[str, Any] | None:
    """One item for the staff item page, any status, with its open claims. None if it isn't on
    the staff member's counters."""
    row = (
        await session.execute(
            select(FoundItem, _here.display_name, _going.display_name)
            .join(_here, _here.id == FoundItem.current_service_counter_id)
            .outerjoin(_going, _going.id == FoundItem.destination_service_counter_id)
            .where(FoundItem.reference_code == reference_code, visible)
        )
    ).first()
    if row is None:
        return None
    item, counter_name, destination_name = row
    survivor = None
    if item.duplicate_of_found_item_id:
        survivor = await session.scalar(
            select(FoundItem.reference_code).where(FoundItem.id == item.duplicate_of_found_item_id)
        )
    claims = await session.execute(
        select(Claim, PublicAccount.email)
        .outerjoin(PublicAccount, PublicAccount.id == Claim.claimant_id)
        .where(Claim.found_item_id == item.id, Claim.status.in_(OPEN_CLAIM_STATUSES))
        .order_by(Claim.created_at)
    )
    photo_ids = await session.scalars(
        select(FoundItemPhoto.id)
        .where(FoundItemPhoto.found_item_id == item.id)
        .order_by(FoundItemPhoto.created_at)
    )
    return {
        "reference_code": item.reference_code,
        "summary": item.public_summary,
        "category_slug": item.category_slug,
        "photo_ids": list(photo_ids),
        "public_photo_id": item.public_photo_id,
        "photo_can_be_public": CATEGORIES[item.category_slug or "other"].photo_can_be_public,
        "status": item.status,
        "shelf_location": item.shelf_location,
        "handed_in_at": item.handed_in_at,
        "counter_name": counter_name,
        "destination_name": destination_name,
        "sent_at": item.transfer_sent_at,
        "overdue": is_overdue(item.transfer_sent_at, now),
        "missing_since": item.missing_from_shelf_at,
        "claims_paused_since": item.claims_paused_at,
        "status_reason": item.status_reason,
        "disposal_method": item.disposal_method,
        "duplicate_of": survivor,
        "claims": [
            {
                "id": claim.id,
                "claim_code": show_code(claim.claim_code),
                "status": claim.status,
                "claimant": mask_email(email) if email else "Walk-in",
                "system_recommendation": claim.system_recommendation,
            }
            for claim, email in claims
        ],
    }
