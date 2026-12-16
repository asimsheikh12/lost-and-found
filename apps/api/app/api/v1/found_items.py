import asyncio
from datetime import UTC, datetime, timedelta
from typing import Annotated

from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from PIL import UnidentifiedImageError
from PIL.Image import DecompressionBombError
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentStaff, on_my_counters
from app.deps import get_queue, get_redis, get_session
from app.schemas.found_items import FoundItemCreated, StaffHome
from core.config import get_settings
from core.db.models import DRAFT_STATUSES, FoundItem
from core.lostfound.custody import log_found_item
from core.lostfound.photos import delete_photo, prepare_photo, save_photo

router = APIRouter(tags=["staff"])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.post(
    "/found-items",
    status_code=201,
    response_model=FoundItemCreated,
    responses={409: {"description": "The same upload is still being saved"}},
)
async def log_item(
    staff: CurrentStaff,
    session: Session,
    redis: Annotated[Redis, Depends(get_redis)],
    queue: Annotated[ArqRedis, Depends(get_queue)],
    idempotency_key: Annotated[str, Header(min_length=16, max_length=64)],
    photos: Annotated[list[UploadFile], File()],
    note: Annotated[str, Form(max_length=1000)] = "",
) -> FoundItemCreated:
    """Saves 1 to 3 photos and a note as a new item, then queues the vision step. A repeat with
    the same Idempotency-Key returns the item already created (flow 6.1)."""
    settings = get_settings()
    if staff.service_counter_id is None:
        raise HTTPException(403, "Only counter staff log items.")
    if not 1 <= len(photos) <= settings.recovery_photo_max_count:
        raise HTTPException(422, f"Add 1 to {settings.recovery_photo_max_count} photos.")

    key = f"idempotency:{staff.id}:{idempotency_key}"
    ttl = timedelta(hours=settings.recovery_idempotency_ttl_hours)
    # A short life for the marker, so a crash mid-save doesn't block retries for a whole day.
    if not await redis.set(key, "saving", nx=True, ex=timedelta(minutes=2)):
        saved = await redis.get(key)
        if saved is None or saved == b"saving":
            raise HTTPException(409, "This item is still saving. Try again in a moment.")
        return FoundItemCreated(reference_code=saved.decode())

    stored: list[tuple[str, str]] = []
    try:
        max_bytes = settings.recovery_photo_max_mb * 1024 * 1024
        for photo in photos:
            upload = await photo.read(max_bytes + 1)
            if len(upload) > max_bytes:
                raise HTTPException(
                    413, f"Each photo must be under {settings.recovery_photo_max_mb} MB."
                )
            try:
                sha, jpeg = await asyncio.to_thread(prepare_photo, upload)
            except (UnidentifiedImageError, DecompressionBombError) as e:
                raise HTTPException(422, "One of the files isn't a photo we can read.") from e
            stored.append((await save_photo(jpeg), sha))
        item = await log_found_item(session, staff, stored, note.strip(), datetime.now(UTC))
        # Commit before queueing, or the job could start before the item exists (section 13).
        await session.commit()
    except BaseException:
        await redis.delete(key)  # let the retry try again
        for storage_key, _ in stored:
            await delete_photo(storage_key)
        raise

    await redis.set(key, item.reference_code, ex=ttl)
    await queue.enqueue_job("describe_found_item", str(item.id))
    return FoundItemCreated(reference_code=item.reference_code)


@router.get("/staff/home", response_model=StaffHome)
async def staff_home(staff: CurrentStaff, session: Session) -> StaffHome:
    """Counts for the staff home screen, for the staff member's counter (or operator)."""
    count, oldest = (
        await session.execute(
            select(func.count(), func.min(FoundItem.handed_in_at)).where(
                FoundItem.status.in_(DRAFT_STATUSES),
                on_my_counters(FoundItem.current_service_counter_id, staff),
            )
        )
    ).one()
    waiting = (datetime.now(UTC) - oldest) // timedelta(minutes=1) if oldest else None
    return StaffHome(drafts_to_review=count, oldest_draft_waiting_minutes=waiting)
