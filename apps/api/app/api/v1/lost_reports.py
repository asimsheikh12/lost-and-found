import uuid
from datetime import UTC, datetime
from typing import Annotated

from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, HTTPException

from app.auth import CurrentPassenger
from app.deps import Session, get_queue
from app.schemas.lost_reports import MyReport, ReportCreated, ReportErrorResponse, ReportIn
from core.lostfound import reports
from core.lostfound.codes import show_code

router = APIRouter(prefix="/lost-reports", tags=["lost reports"])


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
):
    """Files a lost report. It can't be edited afterwards, only withdrawn."""
    try:
        report = await reports.file_report(
            session,
            passenger,
            transit_operator_id=body.transit_operator_id,
            text=body.text,
            lost_on=body.lost_on,
            lost_location=body.lost_location or None,
        )
    except LookupError as e:
        raise HTTPException(404, "Choose a network from the list.") from e
    except reports.ReportRefused as e:
        raise HTTPException(409, {"code": e.code, "message": e.message}) from e
    report_id, code = report.id, report.report_code
    await session.commit()  # before queueing, so the worker always finds the row
    await queue.enqueue_job("extract_lost_report", str(report_id))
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
        await reports.withdraw_report(session, report_id, passenger)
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
        await reports.renew_report(session, report_id, passenger)
    except LookupError as e:
        raise HTTPException(404, "This report can't be extended.") from e
