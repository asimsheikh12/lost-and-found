import uuid
from contextlib import suppress
from datetime import UTC, datetime
from typing import Annotated, Any

from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, HTTPException, Query
from redis.asyncio import Redis

from app.assistant import DeviceCookie, own_conversation
from app.auth import (
    CurrentPassenger,
    CurrentStaff,
    check_login_code,
    email_code,
    verified_account,
)
from app.deps import Session, get_assistant, get_queue, get_redis
from app.schemas.auth import PassengerCodeRequest, PassengerVerify
from app.schemas.lost_reports import (
    MyReport,
    ReportCreated,
    ReportErrorResponse,
    ReportIn,
    StaffReport,
    WalkInReport,
)
from core.lostfound import reports
from core.lostfound.assistant import AssistantGraph, ReportDraft, read_chat
from core.lostfound.codes import show_code

router = APIRouter(prefix="/lost-reports", tags=["lost reports"])

RedisDep = Annotated[Redis, Depends(get_redis)]
NOT_OURS: dict[int | str, dict[str, Any]] = {
    404: {"description": "Not an active walk-in report of your operator"}
}


@router.post(
    "",
    status_code=201,
    response_model=ReportCreated,
    responses={
        404: {"description": "No such network"},
        409: {"model": ReportErrorResponse, "description": "Over a limit, with a typed code"},
    },
)
async def file_report(
    body: ReportIn,
    passenger: CurrentPassenger,
    session: Session,
    queue: Annotated[ArqRedis, Depends(get_queue)],
    assistant: Annotated[AssistantGraph, Depends(get_assistant)],
    device_id: DeviceCookie = None,
):
    """Files a lost report. It can't be edited afterwards, only withdrawn."""
    draft = None
    if body.conversation_id:
        # Not their chat, or gone: what they sent is complete, so it's read like any other report.
        with suppress(HTTPException):
            chat = await own_conversation(body.conversation_id, passenger, session, device_id)
            draft = ReportDraft(**(await read_chat(assistant, chat.id))["draft"])
    try:
        report = await reports.file_report(
            session,
            passenger,
            transit_operator_id=body.transit_operator_id,
            text=body.text,
            lost_on=body.lost_on,
            lost_location=body.lost_location or None,
            draft=draft,
        )
    except LookupError as e:
        raise HTTPException(404, "Choose a network from the list.") from e
    except reports.ReportRefused as e:
        raise HTTPException(409, {"code": e.code, "message": e.message}) from e
    report_id, code = report.id, report.report_code
    job = "index_and_match_lost_report" if report.status == "open" else "extract_lost_report"
    await session.commit()  # before queueing, so the worker always finds the row
    await queue.enqueue_job(job, str(report_id))
    return ReportCreated(report_code=show_code(code))


@router.get("/mine", response_model=list[MyReport])
async def my_reports(passenger: CurrentPassenger, session: Session):
    """The passenger's reports for /me, newest first."""
    return await reports.reports_of(session, passenger, datetime.now(UTC))


@router.post(
    "/{report_id}/withdraw",
    status_code=204,
    responses={404: {"description": "No such open report of yours"}},
)
async def withdraw(report_id: uuid.UUID, passenger: CurrentPassenger, session: Session):
    try:
        await reports.withdraw_report(session, report_id, reports.sent_by(passenger))
    except LookupError as e:
        raise HTTPException(404, "This report isn't open any more.") from e


@router.post(
    "/{report_id}/renew",
    status_code=204,
    responses={404: {"description": "Not yours, not open, extended already or not due yet"}},
)
async def renew(report_id: uuid.UUID, passenger: CurrentPassenger, session: Session):
    """ "Keep looking": extends a report that's about to close, once."""
    try:
        await reports.renew_report(
            session, report_id, reports.sent_by(passenger) & reports.about_to_close()
        )
    except LookupError as e:
        raise HTTPException(404, "This report can't be extended.") from e


# --- For walk-ins, at the counter --------------------------------------------------------------


@router.post(
    "/assisted",
    status_code=201,
    response_model=ReportCreated,
    responses={404: {"description": "Unknown network"}},
)
async def file_for_walk_in(
    body: WalkInReport,
    staff: CurrentStaff,
    session: Session,
    queue: Annotated[ArqRedis, Depends(get_queue)],
):
    """A report for someone without a phone or email, on your own operator. A supervisor picks."""
    try:
        report = await reports.file_walk_in_report(
            session,
            staff,
            transit_operator_id=body.transit_operator_id,
            text=body.text,
            lost_on=body.lost_on,
            lost_location=body.lost_location or None,
        )
    except LookupError as e:
        raise HTTPException(404, "Choose a network from the list.") from e
    await session.commit()  # before queueing, so the worker always finds the row
    await queue.enqueue_job("extract_lost_report", str(report.id))
    return ReportCreated(report_code=show_code(report.report_code))


@router.get("/lookup", response_model=StaffReport, responses=NOT_OURS)
async def lookup(
    code: Annotated[str, Query(min_length=1, max_length=20)], staff: CurrentStaff, session: Session
):
    """Any report of your operator by its code, ignoring letter case and dashes."""
    report = await reports.staff_report(session, code, staff, datetime.now(UTC))
    if report is None:
        raise HTTPException(404, "No report with that code.")
    return report


@router.post("/{report_id}/staff-renew", status_code=204, responses=NOT_OURS)
async def staff_renew(report_id: uuid.UUID, staff: CurrentStaff, session: Session):
    """Extends a walk-in's report, once."""
    try:
        await reports.renew_report(session, report_id, reports.staff_filed(staff))
    except LookupError as e:
        raise HTTPException(404, "This report can't be extended.") from e


@router.post("/{report_id}/staff-withdraw", status_code=204, responses=NOT_OURS)
async def staff_withdraw(report_id: uuid.UUID, staff: CurrentStaff, session: Session):
    try:
        await reports.withdraw_report(session, report_id, reports.staff_filed(staff))
    except LookupError as e:
        raise HTTPException(404, "This report can't be withdrawn here.") from e


@router.post(
    "/{report_id}/attach-email/code",
    status_code=204,
    responses={
        **NOT_OURS,
        429: {"description": "Too many codes"},
        503: {"description": "Email down"},
    },
)
async def attach_email_code(
    report_id: uuid.UUID,
    body: PassengerCodeRequest,
    staff: CurrentStaff,
    session: Session,
    redis: RedisDep,
):
    """Emails a code to the walk-in, who reads it out to get this report's alerts."""
    try:
        await reports.waiting_for_email(session, report_id, staff)
    except LookupError as e:
        raise HTTPException(404, "An email can't be added to this report.") from e
    await email_code(redis, body.email, "counter code")


@router.post(
    "/{report_id}/attach-email",
    status_code=204,
    responses={
        **NOT_OURS,
        401: {"description": "Wrong or expired code"},
        409: {"model": ReportErrorResponse, "description": "The account is over a report limit"},
    },
)
async def attach_email(
    report_id: uuid.UUID,
    body: PassengerVerify,
    staff: CurrentStaff,
    session: Session,
    redis: RedisDep,
):
    """Gives the report to the account once the code checks out. Signs nobody in."""
    if not await check_login_code(redis, body.email, body.code):
        raise HTTPException(401, "That code is wrong or has expired. Send a new one.")
    account_id = await verified_account(session, body.email)
    try:
        await reports.attach_account(session, report_id, staff, account_id)
    except LookupError as e:
        raise HTTPException(404, "An email can't be added to this report.") from e
    except reports.ReportRefused as e:
        raise HTTPException(409, {"code": e.code, "message": e.message}) from e
