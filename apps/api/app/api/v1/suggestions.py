import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentPassenger, CurrentStaff, on_my_counters
from app.deps import Session
from app.schemas.suggestions import SuggestedMatch
from core.db.models import StaffAccount
from core.lostfound import suggestions
from core.lostfound.search import collect_at

router = APIRouter(tags=["matches"])

GONE: dict[int | str, dict[str, Any]] = {
    404: {"description": "Not waiting at your counter any more"}
}


@router.get("/match-candidates", response_model=list[SuggestedMatch])
async def list_suggestions(staff: CurrentStaff, session: Session):
    """Pairs waiting for a staff check on items at my counters, likeliest first."""
    return await suggestions.suggestions(session, on_my_counters(collect_at, staff))


async def _decide(
    session: AsyncSession, candidate_id: uuid.UUID, staff: StaffAccount, is_match: bool
) -> None:
    visible = on_my_counters(collect_at, staff)
    try:
        await suggestions.decide(session, candidate_id, visible, staff, is_match=is_match)
    except LookupError as e:
        raise HTTPException(404, "This suggestion isn't waiting any more.") from e


@router.post("/match-candidates/{candidate_id}/confirm", status_code=204, responses=GONE)
async def confirm(candidate_id: uuid.UUID, staff: CurrentStaff, session: Session):
    """It could be theirs: tells the reporter where the item is. Can't be undone."""
    await _decide(session, candidate_id, staff, is_match=True)


@router.post("/match-candidates/{candidate_id}/dismiss", status_code=204, responses=GONE)
async def dismiss(candidate_id: uuid.UUID, staff: CurrentStaff, session: Session):
    """Not a match. The pair is never suggested again."""
    await _decide(session, candidate_id, staff, is_match=False)


@router.post(
    "/items/{reference_code}/not-mine",
    status_code=204,
    responses={404: {"description": "No match of yours on this item"}},
)
async def not_mine(reference_code: str, passenger: CurrentPassenger, session: Session):
    """The passenger's "This isn't mine", from a passenger who was alerted about the item."""
    try:
        await suggestions.not_mine(session, reference_code, passenger)
    except LookupError as e:
        raise HTTPException(404, "This item isn't matched with a report of yours.") from e
