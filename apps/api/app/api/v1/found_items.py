import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, cast

from arq.connections import ArqRedis
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from PIL import UnidentifiedImageError
from PIL.Image import DecompressionBombError
from redis.asyncio import Redis
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.transfers import mine
from app.auth import CurrentStaff, CurrentSupervisor, on_my_counters
from app.deps import Session, get_queue, get_redis
from app.schemas.found_items import (
    CategoryOut,
    ConfirmDraft,
    Dispose,
    DraftList,
    DraftOut,
    FoundItemCreated,
    HiddenDetailIn,
    InventoryItem,
    PublicPhoto,
    StaffHome,
    StaffItem,
    VoidDraft,
)
from core.config import get_settings
from core.crypto import decrypt
from core.db.models import (
    DRAFT_STATUSES,
    AccessEvent,
    Claim,
    FoundItem,
    FoundItemHiddenDetail,
    FoundItemPhoto,
    ServiceCounter,
    StaffAccount,
)
from core.lostfound import custody, inventory, limits, suggestions, transfers
from core.lostfound.categories import CATEGORIES, DetailKind
from core.lostfound.guards import leaking_fields
from core.lostfound.intake import MAX_ATTEMPTS
from core.lostfound.photos import delete_photo, prepare_photo, read_photo, save_photo
from core.lostfound.search import collect_at

router = APIRouter(tags=["staff"])

REFUSED: dict[int | str, dict[str, Any]] = {
    409: {"description": "The item isn't in a state that allows this"}
}
NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"description": "No such item at your counter"}}

# How the drafts page names each public field, for the redaction message.
FIELD_LABELS = {
    "public_summary": "The public summary",
    "colour": "Colour",
    "brand": "Brand",
    "found_location": "Where it was found",
}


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
        item = await custody.log_found_item(session, staff, stored, note.strip(), datetime.now(UTC))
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
    claims_to_decide = await session.scalar(
        select(func.count())
        .select_from(Claim)
        .join(FoundItem, FoundItem.id == Claim.found_item_id)
        .where(
            Claim.status.in_(("judging_answers", "awaiting_staff_decision")),
            on_my_counters(collect_at, staff),
        )
    )
    return StaffHome(
        drafts_to_review=count,
        oldest_draft_waiting_minutes=waiting,
        claims_to_decide=claims_to_decide or 0,
        suggested_matches=await suggestions.count(session, on_my_counters(collect_at, staff)),
        transfers_due=await transfers.count(session, transfers.due(mine(staff))),
        transfers_arriving=await transfers.count(session, transfers.arriving(mine(staff))),
    )


def _visible(staff: StaffAccount) -> ColumnElement[bool]:
    return on_my_counters(FoundItem.current_service_counter_id, staff)


async def _locked(session: AsyncSession, reference_code: str, staff: StaffAccount) -> FoundItem:
    item = await custody.lock_item(session, reference_code, _visible(staff))
    if item is None:
        raise HTTPException(404, "No item with that reference code at your counter.")
    return item


@router.get("/found-items/drafts", response_model=DraftList)
async def list_drafts(staff: CurrentStaff, session: Session, request: Request) -> DraftList:
    """Drafts on my counters, oldest first, with photos and hidden details. Showing hidden
    details is logged as a review view (section 5.12)."""
    now = datetime.now(UTC)
    items = (
        await session.scalars(
            select(FoundItem)
            .where(FoundItem.status.in_(DRAFT_STATUSES), _visible(staff))
            .order_by(FoundItem.handed_in_at)
        )
    ).all()
    ids = [i.id for i in items]
    photos = (
        await session.execute(
            select(FoundItemPhoto.found_item_id, FoundItemPhoto.id, FoundItemPhoto.upload_sha256)
            .where(FoundItemPhoto.found_item_id.in_(ids))
            .order_by(FoundItemPhoto.created_at)
        )
    ).all()
    details = (
        await session.scalars(
            select(FoundItemHiddenDetail).where(
                FoundItemHiddenDetail.found_item_id.in_(ids),
                FoundItemHiddenDetail.removed_at.is_(None),
            )
        )
    ).all()
    # Same photo on another live item of my operator: probably logged twice.
    duplicates = (
        await session.execute(
            select(FoundItemPhoto.upload_sha256, FoundItem.id, FoundItem.reference_code)
            .add_columns(ServiceCounter.display_name)
            .join(FoundItem, FoundItem.id == FoundItemPhoto.found_item_id)
            .join(ServiceCounter, ServiceCounter.id == FoundItem.current_service_counter_id)
            .where(
                FoundItemPhoto.upload_sha256.in_({sha for _, _, sha in photos}),
                FoundItem.status.not_in(("voided", "returned_to_owner", "disposed")),
                staff.covers(ServiceCounter.transit_operator_id),
            )
            .order_by(FoundItem.handed_in_at)
        )
    ).all()

    drafts = []
    for item in items:
        mine = [(pid, sha) for iid, pid, sha in photos if iid == item.id]
        shas = {sha for _, sha in mine}
        twin = next(
            (f"{ref} at {counter}" for sha, iid, ref, counter in duplicates
             if sha in shas and iid != item.id),
            None,
        )  # fmt: skip
        hidden = [
            HiddenDetailIn(
                detail_kind=cast(DetailKind, d.detail_kind),  # the table only allows these
                value=decrypt(d.value_encrypted),
            )
            for d in details
            if d.found_item_id == item.id and d.value_encrypted is not None
        ]
        if hidden:
            session.add(
                AccessEvent(
                    staff_account_id=staff.id,
                    action="viewed_hidden_details_for_review",
                    found_item_id=item.id,
                    ip_address=request.client.host if request.client else None,
                )
            )
        drafts.append(
            DraftOut(
                reference_code=item.reference_code,
                is_describing=item.status == "awaiting_description",
                waiting_minutes=(now - item.handed_in_at) // timedelta(minutes=1),
                category_slug=item.category_slug,
                colour=item.colour,
                brand=item.brand,
                public_summary=item.public_summary,
                found_location=item.found_location,
                shelf_location=item.shelf_location,
                vision_confidence=item.vision_confidence,
                has_redaction_warning=item.has_redaction_warning,
                vision_failed=item.vision_failed_attempts >= MAX_ATTEMPTS,
                photo_ids=[pid for pid, _ in mine],
                hidden_details=hidden,
                duplicate_of=twin,
            )
        )
    categories = [
        CategoryOut(
            slug=s,
            display_name=c.display_name,
            min_details_for_likely_owner=c.min_details_for_likely_owner,
            photo_can_be_public=c.photo_can_be_public,
        )
        for s, c in CATEGORIES.items()
    ]
    return DraftList(drafts=drafts, categories=categories)


@router.get(
    "/found-items/{reference_code}/photos/{photo_id}",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
)
async def get_photo(
    staff: CurrentStaff,
    session: Session,
    request: Request,
    reference_code: str,
    photo_id: uuid.UUID,
) -> Response:
    """One photo of an item on my counters or on its way to them. Every view is logged."""
    row = (
        await session.execute(
            select(FoundItemPhoto.storage_key, FoundItem.id)
            .join(FoundItem, FoundItem.id == FoundItemPhoto.found_item_id)
            .where(
                FoundItemPhoto.id == photo_id,
                FoundItem.reference_code == reference_code,
                or_(_visible(staff), _at_my_counters(staff)),
            )
        )
    ).first()
    if row is None:
        raise HTTPException(404, "No such photo.")
    session.add(
        AccessEvent(
            staff_account_id=staff.id,
            action="viewed_photo",
            found_item_id=row.id,
            ip_address=request.client.host if request.client else None,
        )
    )
    # private: the browser may keep it, shared caches may not
    headers = {"Cache-Control": "private, max-age=3600"}
    return Response(await read_photo(row.storage_key), media_type="image/jpeg", headers=headers)


@router.post("/found-items/{reference_code}/confirm", status_code=204)
async def confirm(
    staff: CurrentStaff,
    session: Session,
    queue: Annotated[ArqRedis, Depends(get_queue)],
    reference_code: str,
    body: ConfirmDraft,
):
    """Confirms a draft: it goes on the shelf and becomes searchable."""
    if body.category_slug not in CATEGORIES:
        raise HTTPException(422, "Choose a category from the list.")
    public = {
        "public_summary": body.public_summary.strip(),
        "colour": body.colour and body.colour.strip() or None,
        "brand": body.brand and body.brand.strip() or None,
        "found_location": body.found_location.strip(),
    }
    hidden = [(d.detail_kind, d.value.strip()) for d in body.hidden_details if d.value.strip()]
    leaked = leaking_fields(public, hidden)
    if leaked:
        field = {leaked[0]: public[leaked[0]]}
        value = next(v for kind, v in hidden if leaking_fields(field, [(kind, v)]))
        raise HTTPException(
            422,
            f'{FIELD_LABELS[leaked[0]]} gives away the hidden detail "{value}". '
            "Reword it, then confirm.",
        )
    item = await _locked(session, reference_code, staff)
    shelf = body.shelf_location and body.shelf_location.strip() or None
    fields = {"category_slug": body.category_slug, **public, "shelf_location": shelf}
    try:
        await custody.confirm_draft(session, item, staff, fields, hidden, body.public_photo_id)
    except custody.TransitionRefused as e:
        raise HTTPException(409, str(e)) from e
    await session.commit()  # before queueing, or the jobs could find it still a draft
    await queue.enqueue_job("index_and_match_found_item", str(item.id))
    await queue.enqueue_job(
        "prepare_verification_questions", str(item.id), item.latest_question_set_version
    )


@router.post("/found-items/{reference_code}/void", status_code=204)
async def void(staff: CurrentStaff, session: Session, reference_code: str, body: VoidDraft):
    """Discards a duplicate or mistaken entry. Staff void unconfirmed drafts. A supervisor can
    also void an item on a shelf as a duplicate, naming the record that stays. Can't be undone."""
    keep = (body.duplicate_of or "").strip().upper()
    if keep:
        item, survivor = await custody.lock_pair(session, reference_code, keep, _visible(staff))
        if item is None:
            raise HTTPException(404, "No item with that reference code at your counter.")
    else:
        item, survivor = await _locked(session, reference_code, staff), None
    try:
        if item.status in DRAFT_STATUSES:
            await custody.void_draft(session, item, staff, body.reason.strip())
            return
        if staff.role != "supervisor":
            raise HTTPException(403, "Only a supervisor can void a confirmed item.")
        if not keep:
            raise HTTPException(422, "Give the reference code of the record that stays.")
        if survivor is None:
            raise HTTPException(422, "No item with the reference code of the record that stays.")
        await custody.void_duplicate(session, item, staff, body.reason.strip(), survivor)
    except custody.TransitionRefused as e:
        raise HTTPException(409, str(e)) from e


@router.post("/found-items/{reference_code}/describe-again", status_code=204)
async def describe_again(
    staff: CurrentStaff,
    session: Session,
    queue: Annotated[ArqRedis, Depends(get_queue)],
    reference_code: str,
):
    """Runs the vision step again on an unconfirmed draft."""
    item = await _locked(session, reference_code, staff)
    try:
        await custody.describe_again(session, item)
    except custody.TransitionRefused as e:
        raise HTTPException(409, str(e)) from e
    await session.commit()  # before queueing, or the job could find the old status
    await queue.enqueue_job("describe_found_item", str(item.id))


def _at_my_counters(staff: StaffAccount) -> ColumnElement[bool]:
    """Items on my counters or travelling to them: the item page and its actions."""
    return on_my_counters(collect_at, staff)


async def _item(session: AsyncSession, reference_code: str, staff: StaffAccount) -> FoundItem:
    item = await custody.lock_item(session, reference_code, _at_my_counters(staff))
    if item is None:
        raise HTTPException(404, "No item with that reference code at your counter.")
    return item


@router.get("/found-items", response_model=list[InventoryItem])
async def list_inventory(staff: CurrentStaff, session: Session):
    """Items on a shelf or on their way to my counters, missing ones first."""
    return await inventory.inventory(session, _at_my_counters(staff), datetime.now(UTC))


@router.get("/found-items/{reference_code}", response_model=StaffItem, responses=NOT_FOUND)
async def get_staff_item(reference_code: str, staff: CurrentStaff, session: Session):
    """One item in any status, with its open claims (emails masked)."""
    found = await inventory.staff_item(
        session, reference_code.strip().upper(), _at_my_counters(staff), datetime.now(UTC)
    )
    if found is None:
        raise HTTPException(404, "No item with that reference code at your counter.")
    return found


@router.put("/found-items/{reference_code}/public-photo", status_code=204, responses=REFUSED)
async def set_public_photo(
    reference_code: str, body: PublicPhoto, staff: CurrentStaff, session: Session
):
    """Changes which photo passengers see, or takes it down."""
    item = await _item(session, reference_code, staff)
    try:
        await custody.set_public_photo(session, item, body.photo_id)
    except custody.TransitionRefused as e:
        raise HTTPException(409, str(e)) from e


@router.post("/found-items/{reference_code}/mark-missing", status_code=204, responses=REFUSED)
async def mark_missing(reference_code: str, staff: CurrentStaff, session: Session):
    """Can't find it on the shelf: it leaves search until it's found (flow 6.8)."""
    item = await _item(session, reference_code, staff)
    try:
        await custody.mark_missing(session, item, staff)
    except custody.TransitionRefused as e:
        raise HTTPException(409, str(e)) from e


@router.post("/found-items/{reference_code}/mark-found", status_code=204, responses=REFUSED)
async def mark_found(
    reference_code: str,
    staff: CurrentStaff,
    session: Session,
    queue: Annotated[ArqRedis, Depends(get_queue)],
):
    """It turned up: back in search, and claimants told to come get a fresh deadline."""
    item = await _item(session, reference_code, staff)
    try:
        await custody.mark_found(session, item, staff)
    except custody.TransitionRefused as e:
        raise HTTPException(409, str(e)) from e
    await session.commit()  # before queueing, or the job could still find it missing
    await queue.enqueue_job("index_and_match_found_item", str(item.id))


@router.post("/found-items/{reference_code}/dispose", status_code=204, responses=REFUSED)
async def dispose(reference_code: str, body: Dispose, staff: CurrentSupervisor, session: Session):
    """Records a disposal, including an overdue transfer that never arrived. Closes its claims."""
    item = await _item(session, reference_code, staff)
    try:
        await custody.dispose(
            session, item, staff, body.reason.strip(), body.method, datetime.now(UTC)
        )
    except custody.TransitionRefused as e:
        raise HTTPException(409, str(e)) from e


@router.post("/found-items/{reference_code}/resume-claims", status_code=204, responses=REFUSED)
async def resume_claims(reference_code: str, staff: CurrentSupervisor, session: Session):
    """Lifts a claims pause after review. Only answers from now on count towards the next one."""
    item = await _item(session, reference_code, staff)
    if not await limits.resume_claims(session, item):
        raise HTTPException(409, "Claims on this item aren't paused.")
