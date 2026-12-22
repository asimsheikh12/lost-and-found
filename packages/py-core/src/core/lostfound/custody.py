"""The only code that changes a found item's status, counters, transfer columns and question set
versions, and the only code that writes custody events (CAPSTONE_ARCHITECTURE.md section 5.7).
"""

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, func, select, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.crypto import encrypt
from core.db.models import (
    DRAFT_STATUSES,
    OPEN_CLAIM_STATUSES,
    OPEN_MATCH_STATUSES,
    Claim,
    FoundItem,
    FoundItemCustodyEvent,
    FoundItemHiddenDetail,
    FoundItemPhoto,
    FoundItemVerificationQuestion,
    LostReport,
    MatchCandidate,
    ServiceCounter,
    StaffAccount,
    TransitOperator,
    found_item_reference_seq,
)
from core.lostfound import messages
from core.lostfound.categories import CATEGORIES
from core.lostfound.hours import IST
from core.lostfound.indexing import match_again
from core.lostfound.transfers import is_overdue


class TransitionRefused(Exception):
    """The item isn't in a status this change is allowed from. The message is for staff."""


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


async def lock_item(
    session: AsyncSession, reference_code: str, visible: ColumnElement[bool]
) -> FoundItem | None:
    """The item, locked until the transaction ends (SELECT ... FOR UPDATE), or None if it
    doesn't exist or `visible` excludes it. Every status change starts here."""
    return await session.scalar(
        select(FoundItem)
        .where(FoundItem.reference_code == reference_code, visible)
        .with_for_update()
    )


async def lock_pair(
    session: AsyncSession, reference_code: str, other_code: str, visible: ColumnElement[bool]
) -> tuple[FoundItem | None, FoundItem | None]:
    """Locks an item (subject to `visible`) and another record, always in reference code order.
    Voiding A as a duplicate of B depends on B too: without B's lock, two supervisors voiding A
    into B and B into A at once would both pass, and the item would vanish. The fixed order makes
    the second request wait instead of deadlocking."""
    locked: dict[str, FoundItem | None] = {}
    for code in sorted({reference_code, other_code}):
        scope = visible if code == reference_code else true()
        locked[code] = await lock_item(session, code, scope)
    return locked[reference_code], locked[other_code]


def _require(item: FoundItem, allowed: tuple[str, ...], message: str) -> None:
    if item.status not in allowed:
        raise TransitionRefused(message)


async def _remove_hidden_details(session: AsyncSession, item_id: uuid.UUID) -> None:
    """Hidden details are never edited in place: old rows get removed_at (section 5.7)."""
    await session.execute(
        update(FoundItemHiddenDetail)
        .where(
            FoundItemHiddenDetail.found_item_id == item_id,
            FoundItemHiddenDetail.removed_at.is_(None),
        )
        .values(removed_at=func.now())
    )


async def confirm_draft(
    session: AsyncSession,
    item: FoundItem,
    staff: StaffAccount,
    fields: dict[str, Any],
    hidden_details: list[tuple[str, str]],
    public_photo_id: uuid.UUID | None = None,
) -> None:
    """awaiting_review -> held: the item becomes searchable. Clears the intake note, whose
    details now live in hidden details, and starts a new question set version."""
    _require(item, ("awaiting_review",), "Only a draft waiting for review can be confirmed.")
    for name, value in fields.items():
        setattr(item, name, value)
    item.status = "held"
    item.reviewed_by_staff_id = staff.id
    item.reviewed_at = func.now()
    item.staff_note_encrypted = None
    _new_question_set(item)
    await _remove_hidden_details(session, item.id)
    session.add_all(
        FoundItemHiddenDetail(found_item_id=item.id, detail_kind=kind, value_encrypted=encrypt(v))
        for kind, v in hidden_details
    )
    await set_public_photo(session, item, public_photo_id)
    await session.flush()


async def set_public_photo(
    session: AsyncSession, item: FoundItem, photo_id: uuid.UUID | None
) -> None:
    """Shows passengers this one photo of the item, or none."""
    _require(item, ("held", "unclaimed", "in_transit"), "This item isn't in search.")
    if photo_id and not CATEGORIES[item.category_slug or "other"].photo_can_be_public:
        raise TransitionRefused("Photos of this category stay hidden from passengers.")
    if photo_id and not await session.scalar(
        select(FoundItemPhoto.id).where(
            FoundItemPhoto.id == photo_id, FoundItemPhoto.found_item_id == item.id
        )
    ):
        raise TransitionRefused("That photo isn't of this item.")
    item.public_photo_id = photo_id


def _new_question_set(item: FoundItem) -> None:
    """Hands out the next version. New claims wait until its job makes it current (section 5.7)."""
    item.latest_question_set_version += 1
    item.current_question_set_version = None


async def publish_question_set(
    session: AsyncSession,
    item_id: uuid.UUID,
    version: int,
    questions: list[tuple[uuid.UUID, str, str]],
) -> bool:
    """Stores (hidden_detail_id, text, source) rows as question set `version` and makes it
    current. False if a newer version was handed out since. Locks the item, so a second run of
    the same job finds the rows already stored and doesn't write them again."""
    item = await session.scalar(select(FoundItem).where(FoundItem.id == item_id).with_for_update())
    if item is None or item.latest_question_set_version != version:
        return False
    stored = await session.scalar(
        select(FoundItemVerificationQuestion.id)
        .where(
            FoundItemVerificationQuestion.found_item_id == item_id,
            FoundItemVerificationQuestion.question_set_version == version,
        )
        .limit(1)
    )
    if stored is None:
        session.add_all(
            FoundItemVerificationQuestion(
                found_item_id=item_id,
                question_set_version=version,
                hidden_detail_id=detail_id,
                question_text=text,
                source=source,
                position=position,
            )
            for position, (detail_id, text, source) in enumerate(questions, 1)
        )
    item.current_question_set_version = version
    await session.flush()
    return True


async def void_draft(
    session: AsyncSession, item: FoundItem, staff: StaffAccount, reason: str
) -> None:
    """A draft -> voided, for duplicates and mistakes. Photos are kept for the operator's
    retention period, then purged."""
    _require(item, DRAFT_STATUSES, "Only an unconfirmed draft can be voided here.")
    item.status = "voided"
    item.status_reason = reason
    item.staff_note_encrypted = None
    session.add(
        FoundItemCustodyEvent(
            found_item_id=item.id, event_type="voided", recorded_by_staff_id=staff.id
        )
    )
    await _leave(session, item)


async def describe_again(session: AsyncSession, item: FoundItem) -> None:
    """awaiting_review -> awaiting_description, for a fresh try at the vision step. The caller
    commits, then queues describe_found_item."""
    _require(item, ("awaiting_review",), "Only a draft waiting for review can be described again.")
    item.status = "awaiting_description"
    item.vision_failed_attempts = 0
    item.has_redaction_warning = False
    await _remove_hidden_details(session, item.id)
    await session.flush()


async def approve_claim(
    session: AsyncSession,
    item: FoundItem,
    claim_id: uuid.UUID,
    staff: StaffAccount,
    handover: dict[str, Any],
) -> None:
    """held or unclaimed -> returned_to_owner, with the handover details on the approved claim,
    in one transaction. `item` must be locked (lock_item). Every other open claim on the item
    closes as closed_item_unavailable. The caller resolves the linked report first."""
    _require(item, ("held", "unclaimed"), "Only an item on the shelf can be handed over.")
    if item.missing_from_shelf_at is not None:
        raise TransitionRefused("This item is marked missing. Press Found it first.")
    claim = await session.scalar(
        select(Claim).where(Claim.id == claim_id, Claim.found_item_id == item.id).with_for_update()
    )
    if claim is None or claim.status != "awaiting_staff_decision":
        raise TransitionRefused("This claim isn't waiting for a decision.")
    item.status = "returned_to_owner"
    session.add(
        FoundItemCustodyEvent(
            found_item_id=item.id,
            event_type="returned_to_owner",
            from_service_counter_id=item.current_service_counter_id,
            recorded_by_staff_id=staff.id,
        )
    )
    for name, value in handover.items():
        setattr(claim, name, value)
    claim.status = "approved"
    claim.decided_by_staff_id = staff.id
    claim.closed_at = func.now()
    await _leave(session, item)
    await messages.claim_changed(session, claim.id)


async def send_transfer(
    session: AsyncSession, item: FoundItem, staff: StaffAccount, destination_id: uuid.UUID
) -> None:
    """held or unclaimed -> in_transit to another counter of the same operator. `item` must be
    locked. Open claims follow the item to the destination's queue, because staff scope claims by
    the counter an item is at or travelling to."""
    _require(item, ("held", "unclaimed"), "Only an item on the shelf can be sent.")
    if item.missing_from_shelf_at is not None:
        raise TransitionRefused("This item is marked missing from its shelf.")
    operators = dict(
        (
            await session.execute(
                select(ServiceCounter.id, ServiceCounter.transit_operator_id).where(
                    ServiceCounter.id.in_((item.current_service_counter_id, destination_id))
                )
            )
        ).all()
    )
    if destination_id == item.current_service_counter_id or operators.get(
        destination_id
    ) != operators.get(item.current_service_counter_id):
        raise TransitionRefused("Send it to another counter of the same operator.")
    item.status = "in_transit"
    item.destination_service_counter_id = destination_id
    item.transfer_sent_at = func.now()
    item.shelf_location = None
    event = FoundItemCustodyEvent(
        found_item_id=item.id,
        event_type="transfer_sent",
        from_service_counter_id=item.current_service_counter_id,
        to_service_counter_id=destination_id,
        recorded_by_staff_id=staff.id,
    )
    session.add(event)
    await session.flush()
    await messages.item_changed_place(
        session, item, event, claimants="item_moved", reporters="item_moved"
    )


async def _back_on_a_shelf(
    session: AsyncSession,
    item: FoundItem,
    counter_id: uuid.UUID,
    shelf_location: str | None,
    now: datetime,
) -> None:
    """Ends a transfer: the status is worked out again from handed_in_at, so an item past its
    unclaimed date comes back unclaimed, and claimants told to come get a fresh collection
    clock, because they couldn't collect it in between."""
    # Query before changing anything: a flush of a half-changed row fails the transfer CHECKs.
    days = await session.scalar(
        select(TransitOperator.unclaimed_after_days)
        .join(ServiceCounter, ServiceCounter.transit_operator_id == TransitOperator.id)
        .where(ServiceCounter.id == counter_id)
    )
    item.current_service_counter_id = counter_id
    item.status = "unclaimed" if item.handed_in_at + timedelta(days=days or 0) <= now else "held"
    item.destination_service_counter_id = None
    item.transfer_sent_at = None
    item.shelf_location = shelf_location
    await session.execute(
        update(Claim)
        .where(Claim.found_item_id == item.id, Claim.status == "awaiting_staff_decision")
        .values(ready_for_collection_at=func.now())
    )


async def receive_transfer(
    session: AsyncSession,
    item: FoundItem,
    staff: StaffAccount,
    shelf_location: str | None,
    now: datetime,
) -> None:
    """in_transit -> held or unclaimed at the destination, overdue or not. `item` must be locked.
    Leaving search while overdue keeps the item's embedding, so it's searchable again at once.

    Reports filed while it was overdue weren't compared with it, so the caller commits and queues
    index_and_match_found_item.
    """
    _require(item, ("in_transit",), "This item isn't on its way to a counter.")
    sender, destination = item.current_service_counter_id, item.destination_service_counter_id
    assert destination is not None  # a CHECK ties it to in_transit
    await _back_on_a_shelf(session, item, destination, shelf_location, now)
    match_again(item)
    event = FoundItemCustodyEvent(
        found_item_id=item.id,
        event_type="transfer_received",
        from_service_counter_id=sender,
        to_service_counter_id=destination,
        recorded_by_staff_id=staff.id,
    )
    session.add(event)
    await session.flush()
    await messages.item_changed_place(
        session, item, event, claimants="item_ready", reporters="item_ready"
    )


async def cancel_transfer(
    session: AsyncSession,
    item: FoundItem,
    staff: StaffAccount,
    shelf_location: str | None,
    now: datetime,
) -> None:
    """in_transit -> held or unclaimed back at the sending counter, for a wrong item or a wrong
    destination. Refused once overdue: the sender no longer has the item. `item` must be locked."""
    _require(item, ("in_transit",), "This item isn't on its way to a counter.")
    if is_overdue(item.transfer_sent_at, now):
        raise TransitionRefused(
            "An overdue transfer can't be cancelled. Receive it or dispose of it."
        )
    destination = item.destination_service_counter_id
    await _back_on_a_shelf(session, item, item.current_service_counter_id, shelf_location, now)
    event = FoundItemCustodyEvent(
        found_item_id=item.id,
        event_type="transfer_cancelled",
        from_service_counter_id=item.current_service_counter_id,
        to_service_counter_id=destination,
        recorded_by_staff_id=staff.id,
    )
    session.add(event)
    await session.flush()
    await messages.item_changed_place(
        session, item, event, claimants="item_ready", reporters="item_moved"
    )


async def _leave(session: AsyncSession, item: FoundItem) -> None:
    """The item reached returned_to_owner, disposed or voided (section 5.7): its other open
    claims and its open matches close, a claims pause lifts, the missing mark clears (a CHECK
    allows it only on a shelf), passengers stop seeing its photo, and its photos are deleted after
    the operator's retention period or the category's, whichever is shorter. The claimants and the
    alerted reporters are told."""
    item.claims_paused_at = None
    item.public_photo_id = None
    item.missing_from_shelf_at = None
    claims = await session.scalars(
        update(Claim)
        .where(Claim.found_item_id == item.id, Claim.status.in_(OPEN_CLAIM_STATUSES))
        .values(
            status="closed_item_unavailable", closed_at=func.now(), nominated_collector_name=None
        )
        .returning(Claim.id)
    )
    closed_claims = list(claims)
    closed_matches = {}
    for status in OPEN_MATCH_STATUSES:
        matches = await session.scalars(
            update(MatchCandidate)
            .where(MatchCandidate.found_item_id == item.id, MatchCandidate.status == status)
            .values(status="closed_item_unavailable")
            .returning(MatchCandidate.id)
        )
        closed_matches[status] = list(matches)
    days = (
        select(TransitOperator.photo_retention_days)
        .join(ServiceCounter, ServiceCounter.transit_operator_id == TransitOperator.id)
        .where(ServiceCounter.id == item.current_service_counter_id)
        .scalar_subquery()
    )
    if (shorter := CATEGORIES[item.category_slug or "other"].photo_retention_days) is not None:
        days = func.least(days, shorter)
    await session.execute(
        update(FoundItemPhoto)
        .where(FoundItemPhoto.found_item_id == item.id)
        .values(delete_at=func.now() + func.make_interval(0, 0, 0, days))
    )
    await session.flush()
    # A reporter was only ever alerted about a released match.
    await messages.item_left(session, item, closed_claims, closed_matches["released_to_reporter"])


def _event(item: FoundItem, staff: StaffAccount | None, event_type: str) -> FoundItemCustodyEvent:
    return FoundItemCustodyEvent(
        found_item_id=item.id,
        event_type=event_type,
        from_service_counter_id=item.current_service_counter_id,
        recorded_by_staff_id=staff.id if staff else None,
    )


async def mark_unclaimed_items(session: AsyncSession) -> int:
    """held -> unclaimed for every item kept past its operator's unclaimed_after_days (flow 6.6).
    It stays searchable and claimable; a supervisor decides what happens next. Items on their way
    somewhere are worked out when they arrive. Returns how many were marked."""
    days = func.make_interval(0, 0, 0, TransitOperator.unclaimed_after_days)
    due = await session.scalars(
        select(FoundItem)
        .join(ServiceCounter, ServiceCounter.id == FoundItem.current_service_counter_id)
        .join(TransitOperator, TransitOperator.id == ServiceCounter.transit_operator_id)
        .where(FoundItem.status == "held", FoundItem.handed_in_at <= func.now() - days)
        # Items staff are changing right now wait for the next run: no deadlock with a void, which
        # locks two.
        .with_for_update(of=FoundItem, skip_locked=True)
        .execution_options(populate_existing=True)
    )
    items = due.all()
    for item in items:
        item.status = "unclaimed"
        session.add(_event(item, None, "marked_unclaimed"))
    await session.flush()
    return len(items)


async def mark_missing(session: AsyncSession, item: FoundItem, staff: StaffAccount) -> None:
    """Staff can't find it on the shelf (flow 6.8). Not a status change: the item leaves search
    and can't be sent or handed over until it's found. `item` must be locked."""
    _require(item, ("held", "unclaimed"), "Only an item on the shelf can be marked missing.")
    if item.missing_from_shelf_at is not None:
        raise TransitionRefused("This item is already marked missing.")
    item.missing_from_shelf_at = func.now()
    session.add(_event(item, staff, "marked_missing"))
    await session.flush()


async def mark_found(session: AsyncSession, item: FoundItem, staff: StaffAccount) -> None:
    """It turned up. Claimants told to come get a fresh collection clock. `item` must be locked.
    Reports filed while it was missing weren't compared with it, so the caller commits and queues
    index_and_match_found_item."""
    if item.missing_from_shelf_at is None:
        raise TransitionRefused("This item isn't marked missing.")
    item.missing_from_shelf_at = None
    match_again(item)
    await session.execute(
        update(Claim)
        .where(Claim.found_item_id == item.id, Claim.status == "awaiting_staff_decision")
        .values(ready_for_collection_at=func.now())
    )
    event = _event(item, staff, "marked_found")
    session.add(event)
    await session.flush()
    await messages.item_changed_place(
        session, item, event, claimants="item_ready", reporters="item_ready"
    )


async def dispose(
    session: AsyncSession,
    item: FoundItem,
    staff: StaffAccount,
    reason: str,
    method: str,
    now: datetime,
) -> None:
    """held or unclaimed -> disposed, or an overdue transfer with the method `other` (it never
    arrived). Supervisors only: the caller checks the role. `item` must be locked."""
    if item.status == "in_transit":
        if not is_overdue(item.transfer_sent_at, now):
            raise TransitionRefused("A transfer can only be disposed of once it's overdue.")
        if method != "other":
            raise TransitionRefused("An item that never arrived is disposed of as other.")
        item.destination_service_counter_id = None
        item.transfer_sent_at = None
    else:
        _require(
            item, ("held", "unclaimed"), "Only an item on a shelf or overdue can be disposed of."
        )
    item.status = "disposed"
    item.status_reason = reason
    item.disposal_method = method
    session.add(_event(item, staff, "disposed"))
    await _leave(session, item)


async def _hand_on_matches(session: AsyncSession, item: FoundItem, survivor: FoundItem) -> None:
    """Moves the alerts about a duplicate to the record that stays, for reports filed before that
    one was handed in. Later reports were compared with it when they came in. A pair the reporter
    or staff already ruled out stays ruled out, and closes like any other."""
    released = await session.scalars(
        select(MatchCandidate)
        .join(LostReport, LostReport.id == MatchCandidate.lost_report_id)
        .where(
            MatchCandidate.found_item_id == item.id,
            MatchCandidate.status == "released_to_reporter",
            LostReport.status == "open",
            LostReport.created_at < survivor.handed_in_at,
        )
        .order_by(LostReport.id)
        # the report too, so one being withdrawn can't be left with an open match
        .with_for_update(of=LostReport)
    )
    for pair in released.all():
        moved_id = await session.scalar(
            insert(MatchCandidate)
            .values(
                found_item_id=survivor.id,
                lost_report_id=pair.lost_report_id,
                fused_score=pair.fused_score,
                model_verdict=pair.model_verdict,
                reviewed_by_staff_id=pair.reviewed_by_staff_id,
                status="released_to_reporter",
            )
            .on_conflict_do_update(
                index_elements=["found_item_id", "lost_report_id"],
                set_={"status": "released_to_reporter"},
                where=MatchCandidate.status.not_in(
                    ("dismissed_by_reporter", "dismissed_by_staff", "confirmed_by_claim")
                ),
            )
            .returning(MatchCandidate.id)
        )
        if moved_id is not None:
            pair.status = "closed_item_unavailable"  # here, so _leave sends no match_closed
            await messages.tell_reporter(session, moved_id)


async def void_duplicate(
    session: AsyncSession,
    item: FoundItem,
    staff: StaffAccount,
    reason: str,
    survivor: FoundItem,
) -> None:
    """held or unclaimed -> voided, for the same item logged twice. Supervisors only: the caller
    checks the role. `item` and `survivor` must be locked. Its claims close, and the claim page
    points to the record that stays."""
    _require(item, ("held", "unclaimed"), "Only an item on a shelf can be voided as a duplicate.")
    if survivor.id == item.id or survivor.status not in ("held", "unclaimed", "in_transit"):
        raise TransitionRefused("Name another record that's still on a shelf or on its way.")
    operators = set(
        await session.scalars(
            select(ServiceCounter.transit_operator_id).where(
                ServiceCounter.id.in_(
                    (item.current_service_counter_id, survivor.current_service_counter_id)
                )
            )
        )
    )
    if len(operators) != 1:
        raise TransitionRefused("The record that stays must belong to the same operator.")
    item.status = "voided"
    item.status_reason = reason
    item.duplicate_of_found_item_id = survivor.id
    session.add(_event(item, staff, "voided"))
    await _hand_on_matches(session, item, survivor)
    await _leave(session, item)
