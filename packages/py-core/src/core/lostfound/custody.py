"""The only code that changes a found item's status, counters, transfer columns and question set
versions, and the only code that writes custody events (CAPSTONE_ARCHITECTURE.md section 5.7).
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from core.crypto import encrypt
from core.db.models import (
    FoundItem,
    FoundItemCustodyEvent,
    FoundItemPhoto,
    StaffAccount,
    found_item_reference_seq,
)
from core.lostfound.hours import IST


async def next_reference_code(session: AsyncSession, at: datetime) -> str:
    """LF-2026-00412: the year in IST and the next number from the sequence. Numbers past 99999
    just get longer."""
    number = await session.scalar(found_item_reference_seq.next_value())
    return f"LF-{at.astimezone(IST).year}-{number:05d}"


async def log_found_item(
    session: AsyncSession,
    staff: StaffAccount,
    photos: list[tuple[str, str]],
    note: str,
    now: datetime,
) -> FoundItem:
    """A new item at the staff member's counter, waiting for the vision step.

    photos: (storage_key, upload_sha256) pairs. handed_in_at and created_at both default to the
    transaction's now(), which keeps the CHECK that they are equal.
    """
    if staff.service_counter_id is None:
        raise ValueError("Only counter staff log items")
    item = FoundItem(
        id=uuid.uuid4(),
        reference_code=await next_reference_code(session, now),
        current_service_counter_id=staff.service_counter_id,
        status="awaiting_description",
        staff_note_encrypted=encrypt(note) if note else None,  # staff type wallet contents here
    )
    session.add(item)
    session.add_all(
        FoundItemPhoto(found_item_id=item.id, storage_key=key, upload_sha256=sha)
        for key, sha in photos
    )
    session.add(
        FoundItemCustodyEvent(
            found_item_id=item.id,
            event_type="handed_in",
            to_service_counter_id=staff.service_counter_id,
            recorded_by_staff_id=staff.id,
        )
    )
    await session.flush()
    return item


async def finish_description(
    session: AsyncSession, item_id: uuid.UUID, fields: dict[str, Any], failed: bool = False
) -> bool:
    """awaiting_description -> awaiting_review, with the vision step's fields (empty after the
    last failed attempt). False if another run already moved the item: a job can run twice."""
    values = {**fields, "status": "awaiting_review"}
    if failed:
        values["vision_failed_attempts"] = FoundItem.vision_failed_attempts + 1
    moved = await session.scalar(
        update(FoundItem)
        .where(FoundItem.id == item_id, FoundItem.status == "awaiting_description")
        .values(values)
        .returning(FoundItem.id)
    )
    return moved is not None
