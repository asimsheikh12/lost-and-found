from datetime import UTC, datetime
from typing import Annotated, Any

from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentStaff, on_my_counters
from app.deps import Session, get_queue
from app.schemas.transfers import OnShelf, SendTransfer, TransferList
from core.db.models import FoundItem, StaffAccount
from core.lostfound import custody, transfers

router = APIRouter(tags=["staff"])

REFUSED: dict[int | str, dict[str, Any]] = {
    409: {"description": "The item isn't in a state that allows this"}
}


def mine(staff: StaffAccount):
    """Scopes a counter column to the staff member's counter, or a supervisor's operator."""
    return lambda column: on_my_counters(column, staff)


@router.get("/transfers", response_model=TransferList)
async def list_transfers(staff: CurrentStaff, session: Session):
    """Items due to be sent from my counters, on their way here, and sent but not arrived."""
    now = datetime.now(UTC)
    return {
        "due": await transfers.listed(session, transfers.due(mine(staff)), now),
        "arriving": await transfers.listed(session, transfers.arriving(mine(staff)), now),
        "sent": await transfers.listed(session, transfers.sent(mine(staff)), now),
    }


async def _locked(session: AsyncSession, reference_code: str, counter_column, staff: StaffAccount):
    item = await custody.lock_item(session, reference_code, on_my_counters(counter_column, staff))
    if item is None:
        raise HTTPException(404, "No item with that reference code for your counter.")
    return item


@router.post("/found-items/{reference_code}/transfer", status_code=204, responses=REFUSED)
async def send(reference_code: str, body: SendTransfer, staff: CurrentStaff, session: Session):
    """Marks an item sent to another counter of the same operator."""
    item = await _locked(session, reference_code, FoundItem.current_service_counter_id, staff)
    try:
        await custody.send_transfer(session, item, staff, body.destination_service_counter_id)
    except custody.TransitionRefused as e:
        raise HTTPException(409, str(e)) from e


@router.post("/found-items/{reference_code}/receive", status_code=204, responses=REFUSED)
async def receive(
    reference_code: str,
    body: OnShelf,
    staff: CurrentStaff,
    session: Session,
    queue: Annotated[ArqRedis, Depends(get_queue)],
):
    """Receives an item on its way to my counter, overdue or not."""
    item = await _locked(session, reference_code, FoundItem.destination_service_counter_id, staff)
    try:
        await custody.receive_transfer(session, item, staff, body.shelf_location, datetime.now(UTC))
    except custody.TransitionRefused as e:
        raise HTTPException(409, str(e)) from e
    await session.commit()  # before queueing, or the job could find it still overdue
    await queue.enqueue_job("index_and_match_found_item", str(item.id))


@router.post("/found-items/{reference_code}/transfer/cancel", status_code=204, responses=REFUSED)
async def cancel(reference_code: str, body: OnShelf, staff: CurrentStaff, session: Session):
    """Cancels a transfer my counter sent, before it arrives and before it's overdue."""
    item = await _locked(session, reference_code, FoundItem.current_service_counter_id, staff)
    try:
        await custody.cancel_transfer(session, item, staff, body.shelf_location, datetime.now(UTC))
    except custody.TransitionRefused as e:
        raise HTTPException(409, str(e)) from e
