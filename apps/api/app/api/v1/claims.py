import uuid
from datetime import UTC, datetime
from typing import Annotated

from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentPassenger
from app.deps import get_queue, get_session
from app.schemas.claims import (
    AnswersIn,
    ClaimCreated,
    ClaimErrorResponse,
    ClaimStart,
    PassengerClaim,
)
from core.lostfound import claims
from core.lostfound.claims import ClaimRefused

router = APIRouter(tags=["claims"])

Session = Annotated[AsyncSession, Depends(get_session)]
REFUSED = {409: {"model": ClaimErrorResponse, "description": "Refused, with a typed code"}}
NOT_FOUND = {404: {"description": "No such claim of yours"}}


def _refused(e: ClaimRefused) -> HTTPException:
    detail = {"code": e.code, "message": e.message, "claim_id": e.claim_id and str(e.claim_id)}
    return HTTPException(409, detail)


@router.post("/claims", status_code=201, response_model=ClaimCreated, responses=REFUSED)
async def start_claim(body: ClaimStart, passenger: CurrentPassenger, session: Session):
    """ "This is mine": starts a claim on a publicly searchable item."""
    try:
        claim = await claims.start_claim(session, body.reference_code, passenger)
    except ClaimRefused as e:
        raise _refused(e) from e
    return ClaimCreated(id=claim.id)


@router.get("/claims/{claim_id}", response_model=PassengerClaim, responses=NOT_FOUND)
async def get_claim(claim_id: uuid.UUID, passenger: CurrentPassenger, session: Session):
    """The claimant's view of their claim."""
    view = await claims.claim_for_claimant(session, claim_id, passenger, datetime.now(UTC))
    if view is None:
        raise HTTPException(404, "No such claim.")
    return view


@router.post("/claims/{claim_id}/answers", status_code=204, responses={**REFUSED, **NOT_FOUND})
async def submit_answers(
    claim_id: uuid.UUID,
    body: AnswersIn,
    passenger: CurrentPassenger,
    session: Session,
    queue: Annotated[ArqRedis, Depends(get_queue)],
):
    """One answer per question, null for "Not sure". Every question needs one."""
    answers = {a.question_id: a.answer for a in body.answers}
    try:
        await claims.submit_answers(session, claim_id, passenger, answers)
    except LookupError as e:
        raise HTTPException(404, "No such claim.") from e
    except ClaimRefused as e:
        raise _refused(e) from e
    await session.commit()  # before queueing, or the job could find the claim unanswered
    await queue.enqueue_job("judge_claim_answers", str(claim_id))


@router.post("/claims/{claim_id}/withdraw", status_code=204, responses={**REFUSED, **NOT_FOUND})
async def withdraw(claim_id: uuid.UUID, passenger: CurrentPassenger, session: Session):
    """Withdraws a claim that hasn't been answered yet."""
    try:
        await claims.withdraw_claim(session, claim_id, passenger)
    except LookupError as e:
        raise HTTPException(404, "No such claim.") from e
    except ClaimRefused as e:
        raise _refused(e) from e
