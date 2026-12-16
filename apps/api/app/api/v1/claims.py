import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentPassenger, CurrentStaff, on_my_counters
from app.deps import get_queue, get_session
from app.schemas.claims import (
    AnswersIn,
    Approve,
    ClaimCreated,
    ClaimErrorResponse,
    ClaimLookup,
    ClaimStart,
    Decision,
    MyClaim,
    PassengerClaim,
    QueuedClaim,
    RequestProof,
    StaffClaim,
)
from core.db.models import AccessEvent, StaffAccount
from core.lostfound import claims, custody
from core.lostfound.claims import ClaimRefused
from core.lostfound.search import collect_at

router = APIRouter(tags=["claims"])

Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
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


def _visible(staff: StaffAccount):
    return on_my_counters(collect_at, staff)


# Staff routes come before /claims/{claim_id}, so "lookup" and "queue" aren't read as ids.


@router.get("/claims/lookup", response_model=ClaimLookup, responses=NOT_FOUND)
async def lookup(
    code: Annotated[str, Query(min_length=1, max_length=20)], staff: CurrentStaff, session: Session
):
    """Finds a claim by the code a claimant shows, ignoring letter case and dashes, within
    your operator."""
    found = await claims.lookup_claim(session, code, _visible(staff), staff)
    if found is None:
        raise HTTPException(404, "No claim with that code.")
    claim_id, counter_name = found
    return ClaimLookup(claim_id=claim_id, counter_name=counter_name)


@router.get("/claims/queue", response_model=list[QueuedClaim])
async def claim_queue(staff: CurrentStaff, session: Session):
    """Answered claims on your counters, likely owners first."""
    return await claims.claim_queue(session, _visible(staff))


@router.get("/staff/claims/{claim_id}", response_model=StaffClaim, responses=NOT_FOUND)
async def staff_claim(claim_id: uuid.UUID, staff: CurrentStaff, session: Session, request: Request):
    """A claim with its answers, verdicts and hidden details once answered. Showing hidden
    details is logged with the claim (section 16)."""
    found = await claims.staff_claim(session, claim_id, _visible(staff))
    if found is None:
        raise HTTPException(404, "No such claim on your counters.")
    claim, item, view = found
    # One entry per staff member per claim per hour: the page refreshes itself while judging.
    recent = select(AccessEvent.id).where(
        AccessEvent.staff_account_id == staff.id,
        AccessEvent.claim_id == claim.id,
        AccessEvent.created_at > func.now() - timedelta(hours=1),
    )
    if view["answers"] and not await session.scalar(recent.limit(1)):
        session.add(
            AccessEvent(
                staff_account_id=staff.id,
                action="viewed_hidden_details",
                found_item_id=item.id,
                claim_id=claim.id,
                ip_address=request.client.host if request.client else None,
            )
        )
    return view


@router.post(
    "/claims/{claim_id}/decide-without-recommendation",
    status_code=204,
    responses={**REFUSED, **NOT_FOUND},
)
async def decide_without_recommendation(claim_id: uuid.UUID, staff: CurrentStaff, session: Session):
    """Skips slow judging while the claimant waits at the counter."""
    try:
        await claims.decide_without_recommendation(session, claim_id, _visible(staff))
    except LookupError as e:
        raise HTTPException(404, "No such claim on your counters.") from e
    except ClaimRefused as e:
        raise _refused(e) from e


@router.post(
    "/claims/{claim_id}/request-proof", status_code=204, responses={**REFUSED, **NOT_FOUND}
)
async def request_proof(
    claim_id: uuid.UUID, body: RequestProof, staff: CurrentStaff, session: Session
):
    """ "Come back with more proof". The claim stays open."""
    try:
        await claims.request_proof(session, claim_id, _visible(staff), body.proof_requested)
    except LookupError as e:
        raise HTTPException(404, "No such claim on your counters.") from e
    except ClaimRefused as e:
        raise _refused(e) from e


@router.post("/claims/{claim_id}/decision", status_code=204, responses={**REFUSED, **NOT_FOUND})
async def decide(claim_id: uuid.UUID, body: Decision, staff: CurrentStaff, session: Session):
    """Approve, which is the handover and carries its details, or reject with a reason."""
    try:
        if isinstance(body, Approve):
            handover = body.model_dump(exclude={"decision"})
            await claims.approve(session, claim_id, _visible(staff), staff, handover)
        else:
            await claims.reject_claim(
                session,
                claim_id,
                _visible(staff),
                staff,
                body.rejection_reason_code,
                body.decision_reason,
            )
    except LookupError as e:
        raise HTTPException(404, "No such claim on your counters.") from e
    except custody.TransitionRefused as e:
        raise HTTPException(409, {"code": "transition_refused", "message": str(e)}) from e
    except ClaimRefused as e:
        raise _refused(e) from e


@router.get("/claims/mine", response_model=list[MyClaim])
async def my_claims(passenger: CurrentPassenger, session: Session):
    """The passenger's claims for /me, newest first."""
    return await claims.claims_of(session, passenger, datetime.now(UTC))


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
