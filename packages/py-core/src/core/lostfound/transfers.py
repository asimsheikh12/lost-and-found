"""The staff transfers page (flow 6.5): items due to be sent, items on their way to a counter, and
items a counter sent that haven't arrived. Each list is a query worked out when the page loads,
so the staff home counts the same rows."""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from core.config import get_settings
from core.db.models import Claim, FoundItem, ServiceCounter, TransitOperator

_here = aliased(ServiceCounter)
_central = aliased(ServiceCounter)
_other = aliased(ServiceCounter)


def due(visible_counter) -> Select:
    """Items on a shelf longer than their operator's transfer time, at a counter that isn't the
    central office. Missing items can't be sent. An item with a claimant told to come stays put
    for recovery_transfer_hold_for_collection_hours, so they don't travel to an empty counter.
    `visible_counter(column)` scopes by the counter the item is at."""
    hold = timedelta(hours=get_settings().recovery_transfer_hold_for_collection_hours)
    awaiting_collection = exists().where(
        Claim.found_item_id == FoundItem.id,
        Claim.status == "awaiting_staff_decision",
        Claim.ready_for_collection_at > func.now() - hold,
    )
    return (
        select(FoundItem, _central.id, _central.display_name)
        .join(_here, _here.id == FoundItem.current_service_counter_id)
        .join(TransitOperator, TransitOperator.id == _here.transit_operator_id)
        .join(
            _central,
            (_central.transit_operator_id == TransitOperator.id) & _central.is_central_office,
        )
        .where(
            visible_counter(FoundItem.current_service_counter_id),
            FoundItem.status.in_(("held", "unclaimed")),
            FoundItem.missing_from_shelf_at.is_(None),
            ~_here.is_central_office,
            FoundItem.handed_in_at
            <= func.now()
            - func.make_interval(0, 0, 0, 0, TransitOperator.transfer_to_central_after_hours),
            ~awaiting_collection,
        )
        .order_by(FoundItem.handed_in_at)
    )


def arriving(visible_counter) -> Select:
    """Items on their way to the staff member's counter, with where they come from."""
    return (
        select(FoundItem, _other.display_name)
        .join(_other, _other.id == FoundItem.current_service_counter_id)
        .where(
            FoundItem.status == "in_transit",
            visible_counter(FoundItem.destination_service_counter_id),
        )
        .order_by(FoundItem.transfer_sent_at)
    )


def sent(visible_counter) -> Select:
    """Items the staff member's counter sent that haven't arrived, with where they're going."""
    return (
        select(FoundItem, _other.display_name)
        .join(_other, _other.id == FoundItem.destination_service_counter_id)
        .where(
            FoundItem.status == "in_transit",
            visible_counter(FoundItem.current_service_counter_id),
        )
        .order_by(FoundItem.transfer_sent_at)
    )


def is_overdue(sent_at: datetime | None, now: datetime) -> bool:
    """Sent recovery_transfer_overdue_hours ago or more: it leaves search, and the sender can't
    cancel it any more."""
    hours = get_settings().recovery_transfer_overdue_hours
    return sent_at is not None and sent_at + timedelta(hours=hours) <= now


async def count(session: AsyncSession, query: Select) -> int:
    return await session.scalar(select(func.count()).select_from(query.subquery())) or 0


async def listed(session: AsyncSession, query: Select, now: datetime) -> list[dict[str, Any]]:
    """Rows for the page. `query` is one of the lists above: (item, [counter id,] counter name)."""
    rows = []
    for item, *counter in await session.execute(query):
        sent_at = item.transfer_sent_at
        rows.append(
            {
                "reference_code": item.reference_code,
                "summary": item.public_summary,
                "shelf_location": item.shelf_location,
                "handed_in_at": item.handed_in_at,
                "sent_at": sent_at,
                "overdue": is_overdue(sent_at, now),
                "counter_id": counter[0] if len(counter) == 2 else None,
                "counter_name": counter[-1],
            }
        )
    return rows
