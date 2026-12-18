import uuid
from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from app.auth import OptionalPassenger
from app.deps import Session
from app.limits import limit_lookups
from app.schemas.items import ItemPage, ItemSummary, ServiceCounterOut
from core.db.models import ServiceCounter, TransitOperator
from core.lostfound.hours import open_status
from core.lostfound.search import get_public_item, narrowed, search_items

router = APIRouter(tags=["items"])


@router.get(
    "/search",
    response_model=list[ItemSummary],
    responses={429: {"description": "Too many lookups from this address"}},
    dependencies=[Depends(limit_lookups)],
)
async def search(
    session: Session,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    operator_id: uuid.UUID | None = None,
    # pydantic compares dates with ge too; FastAPI's type hint only allows numbers.
    lost_on: Annotated[date | None, Query(ge=date(2000, 1, 1))] = None,  # pyright: ignore[reportArgumentType]
):
    """Publicly searchable items matching a description, best first, at most 10. They can be
    narrowed to one network, and to items handed in since the day before `lost_on`."""
    network = TransitOperator.id == operator_id if operator_id else None
    return await search_items(session, q, datetime.now(UTC), 10, *narrowed(network, lost_on))


@router.get(
    "/items/{reference_code}",
    response_model=ItemPage,
    responses={
        404: {"description": "No longer available, or never existed"},
        429: {"description": "Too many lookups from this address"},
    },
    dependencies=[Depends(limit_lookups)],
)
async def get_item(session: Session, reference_code: str, viewer: OptionalPassenger):
    """One publicly searchable item and where to collect it. A passenger who was alerted about it
    also sees it while it's missing from its shelf or delayed."""
    item = await get_public_item(session, reference_code, datetime.now(UTC), viewer)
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
            operator_id=counter.transit_operator_id,
            short_code=counter.short_code,
            display_name=counter.display_name,
            station_name=counter.station_name,
            operator_name=operator_name,
            open_status=open_status(counter.opening_hours, now),
        )
        for counter, operator_name in rows
    ]
