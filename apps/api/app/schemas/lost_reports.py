import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, StringConstraints

from core.lostfound.hours import IST


def _not_in_the_future(day: date) -> date:
    if day > datetime.now(IST).date():
        raise ValueError("The date can't be in the future.")
    return day


class ReportIn(BaseModel):
    transit_operator_id: uuid.UUID
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=1000)]
    lost_on: Annotated[date, AfterValidator(_not_in_the_future)]  # the earliest likely day
    lost_location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""


class ReportCreated(BaseModel):
    report_code: str


class ReportError(BaseModel):
    code: str  # open_report_limit or new_report_limit
    message: str


class ReportErrorResponse(BaseModel):
    detail: ReportError


class ReportChecks(BaseModel):
    """What has happened behind an open report."""

    items: int  # handed in across the network since `since`
    counters: int
    since: datetime
    last_checked_at: datetime | None  # None until the first check is done


class MyReport(BaseModel):
    """One of the passenger's reports on /me."""

    id: uuid.UUID
    report_code: str
    status: str
    text: str | None  # their own words; None after the purge
    operator_name: str
    lost_on: date | None
    filed_at: datetime
    expires_at: datetime | None  # None while the report is being read
    can_renew: bool  # "Keep looking" works now
    checks: ReportChecks | None  # only while it's open
    next_steps: list[str]  # "Other things you can do"
