from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_session
from app.schemas.items import ItemSummary, ServiceCounterOut
from core.db.models import ServiceCounter, TransitOperator
from core.lostfound.hours import open_status
from core.lostfound.search import get_public_item, search_items

router = APIRouter(tags=["items"])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/search", response_model=list[ItemSummary])
async def search(session: Session, q: Annotated[str, Query(min_length=1, max_length=200)]):
    """Publicly searchable items matching a description, best first, at most 10."""
    return await search_items(session, q, datetime.now(UTC))


@router.get(
    "/items/{reference_code}",
    response_model=ItemSummary,
    responses={404: {"description": "No longer available, or never existed"}},
)
async def get_item(session: Session, reference_code: str):
    """One publicly searchable item and where to collect it."""
    item = await get_public_item(session, reference_code, datetime.now(UTC))
    if item is None:
        raise HTTPException(404, "This item is no longer available.")
    return item


@router.get("/service-counters", response_model=list[ServiceCounterOut])
async def service_counters(session: Session):
    """Every counter the service covers, with "open now"."""
    now = datetime.now(UTC)
    rows = await session.execute(
        select(ServiceCounter, TransitOperator.name)
        .join(TransitOperator)
        .order_by(TransitOperator.name, ServiceCounter.display_name)
    )
    return [
        ServiceCounterOut(
            short_code=counter.short_code,
            display_name=counter.display_name,
            station_name=counter.station_name,
            operator_name=operator_name,
            open_status=open_status(counter.opening_hours, now),
        )
        for counter, operator_name in rows
    ]
