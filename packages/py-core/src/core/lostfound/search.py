"""Public search and item lookups (section 8).

Everything here returns safe summaries built from an allow-list of public columns, so a
passenger never receives hidden details, photos, staff notes or internal ids.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from core.db.models import FoundItem, ServiceCounter
from core.lostfound.hours import open_status

# shortcut: an in_transit item stays searchable even when its transfer is overdue; add the
# overdue rule with transfers in milestone 3, before any item can be in transit.
PUBLIC_STATUSES = ("held", "unclaimed", "in_transit")

_holder = aliased(ServiceCounter)
_destination = aliased(ServiceCounter)


def _summaries() -> Select:
    """Public items with the counter to collect from: the destination while in transit."""
    return (
        select(FoundItem, _holder, _destination)
        .join(_holder, _holder.id == FoundItem.current_service_counter_id)
        .outerjoin(_destination, _destination.id == FoundItem.destination_service_counter_id)
        .where(FoundItem.status.in_(PUBLIC_STATUSES))
    )


def _summary(
    item: FoundItem, holder: ServiceCounter, destination: ServiceCounter | None, now: datetime
) -> dict[str, Any]:
    counter = destination or holder
    return {
        "reference_code": item.reference_code,
        "summary": item.public_summary,
        "category_slug": item.category_slug,
        "handed_in_at": item.handed_in_at,
        "counter_name": counter.display_name,
        "in_transit": destination is not None,
        "open_status": open_status(counter.opening_hours, now),
        "location_note": counter.location_note,
        "map_url": counter.map_url,
    }


async def search_items(
    session: AsyncSession, q: str, now: datetime, limit: int = 10
) -> list[dict[str, Any]]:
    """Keyword search over public text, best first. Every word must appear (websearch syntax).

    shortcut: keyword only; the vector half and RRF merge arrive with indexing (milestone 2).
    """
    query = func.websearch_to_tsquery("simple", q)
    rank = func.ts_rank(FoundItem.public_text_tsv, query)
    rows = await session.execute(
        _summaries()
        .where(FoundItem.public_text_tsv.op("@@")(query))
        .order_by(rank.desc(), FoundItem.handed_in_at.desc())
        .limit(limit)
    )
    return [_summary(*row, now) for row in rows]


async def get_public_item(
    session: AsyncSession, reference_code: str, now: datetime
) -> dict[str, Any] | None:
    """None for an item that isn't publicly searchable, the same as for a code that never
    existed, so the answer reveals nothing about drafts, returned or voided items."""
    row = (
        await session.execute(_summaries().where(FoundItem.reference_code == reference_code))
    ).first()
    return _summary(*row, now) if row else None
