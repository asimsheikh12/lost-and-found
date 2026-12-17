"""Public search and item lookups (section 8).

Everything here returns safe summaries built from an allow-list of public columns, so a
passenger never receives hidden details, photos, staff notes or internal ids.
"""

import asyncio
import uuid
from collections.abc import Hashable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, cast, func, or_, select, text
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from core.config import get_settings
from core.db.models import FoundItem, LostReport, ServiceCounter
from core.llm import get_embeddings
from core.lostfound.hours import open_status


def searchable() -> ColumnElement[bool]:
    """Publicly searchable (section 5.6): on a shelf, or on a transfer that isn't overdue, and not
    marked missing. Only these items can be found, indexed or claimed."""
    overdue = timedelta(hours=get_settings().recovery_transfer_overdue_hours)
    return and_(
        FoundItem.missing_from_shelf_at.is_(None),
        or_(
            FoundItem.status.in_(("held", "unclaimed")),
            and_(
                FoundItem.status == "in_transit", FoundItem.transfer_sent_at > func.now() - overdue
            ),
        ),
    )


# Where a claimant collects the item: the destination while in transit. Staff see a claim at this
# counter, so open claims move with a transfer (flow 6.5).
collect_at = func.coalesce(
    FoundItem.destination_service_counter_id, FoundItem.current_service_counter_id
)

_holder = aliased(ServiceCounter)
_destination = aliased(ServiceCounter)


def with_counters() -> Select:
    """Items with the counter to collect from: the destination while in transit."""
    return (
        select(FoundItem, _holder, _destination)
        .join(_holder, _holder.id == FoundItem.current_service_counter_id)
        .outerjoin(_destination, _destination.id == FoundItem.destination_service_counter_id)
    )


def _summaries() -> Select:
    return with_counters().where(searchable())


def summary(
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


def rrf[T: Hashable](rankings: list[list[T]], k: int) -> dict[T, float]:
    """Reciprocal rank fusion: each key scores the sum of 1 / (k + rank) over the lists it's in.
    Best first."""
    scores: dict[T, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1 / (k + rank)
    return dict(sorted(scores.items(), key=lambda pair: pair[1], reverse=True))


async def hybrid(
    session: AsyncSession,
    table: type[FoundItem] | type[LostReport],
    where: ColumnElement[bool],
    query: ColumnElement,
    vector: list[float] | None,
) -> dict[uuid.UUID, float]:
    """Ids of the rows that fit best with their fused scores, best first. The vector list finds
    "dark blue bag" for "navy backpack", the keyword list finds exact brands and words."""
    settings = get_settings()
    if table is FoundItem:
        words, embedding = FoundItem.public_text_tsv, FoundItem.public_embedding
    else:
        words, embedding = LostReport.search_text_tsv, LostReport.embedding
    keyword = (
        select(table.id)
        .where(where, words.op("@@")(query))
        .order_by(func.ts_rank(words, query).desc(), table.created_at.desc())
        .limit(settings.recovery_search_candidates)
    )
    distance = embedding.cosine_distance(vector)
    semantic = (
        select(table.id)
        # without a floor the nearest 20 always come back, related or not
        .where(where, distance <= 1 - settings.recovery_search_min_similarity)
        .order_by(distance)
        .limit(settings.recovery_search_candidates)
    )
    lists = [list(await session.scalars(keyword)), list(await session.scalars(semantic))]
    return rrf(lists, settings.recovery_rrf_k)


async def any_word(session: AsyncSession, description: str) -> ColumnElement:
    """A keyword query for any word of a whole description. Two descriptions of one item never
    share every word, which is what websearch syntax asks for. English filler words ("the",
    "with") are left out, or they'd match everything."""
    words = await session.scalar(
        text(
            "SELECT coalesce(string_agg(quote_literal(lexeme), ' | '), '') "
            "FROM unnest(to_tsvector('simple', :description)) "
            "WHERE ts_lexize('english_stem', lexeme) <> '{}'"
        ),
        {"description": description},
    )
    return cast(words, TSQUERY)


async def search_items(
    session: AsyncSession, q: str, now: datetime, limit: int = 10
) -> list[dict[str, Any]]:
    """Hybrid search over public text, best first (websearch syntax)."""
    vector = await asyncio.to_thread(get_embeddings().embed_query, q)  # CPU work, off the loop
    query = func.websearch_to_tsquery("simple", q)
    best = list(await hybrid(session, FoundItem, searchable(), query, vector))[:limit]
    rows = {
        row[0].id: row for row in await session.execute(_summaries().where(FoundItem.id.in_(best)))
    }
    return [summary(*rows[i], now) for i in best if i in rows]


async def get_public_item(
    session: AsyncSession, reference_code: str, now: datetime
) -> dict[str, Any] | None:
    """None for an item that isn't publicly searchable, the same as for a code that never
    existed, so the answer reveals nothing about drafts, returned or voided items."""
    row = (
        await session.execute(_summaries().where(FoundItem.reference_code == reference_code))
    ).first()
    return summary(*row, now) if row else None
