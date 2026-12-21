import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, StringConstraints

from app.schemas.items import ItemSummary
from core.lostfound.hours import IST


def _not_in_the_future(day: date) -> date:
    if day > datetime.now(IST).date():
        raise ValueError("The date can't be in the future.")
    return day


class _Loss(BaseModel):
    """What was lost, when and where."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=1000)]
    lost_on: Annotated[date, AfterValidator(_not_in_the_future)]  # the earliest likely day
    lost_location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""


class WalkInReport(_Loss):
    """What staff type for someone at the counter."""

    # Only a supervisor picks the network. For counter staff it's always their own.
    transit_operator_id: uuid.UUID | None = None


class ReportIn(_Loss):
    """From a passenger, who says which network."""

    transit_operator_id: uuid.UUID
    # The assistant's chat this report comes from. Its draft is read here, never from the browser.
    conversation_id: uuid.UUID | None = None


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


class ReportMatch(ItemSummary):
    staff_locating: bool  # missing from its shelf: don't send the person there yet
    delayed: bool
    at_my_counter: bool  # I can open its staff page


class StaffReport(BaseModel):
    """A report staff looked up by its code."""

    id: uuid.UUID
    report_code: str
    status: str
    text: str | None
    lost_on: date | None
    lost_location: str | None
    filed_at: datetime
    closes_at: datetime
    filed_by_staff: bool  # for a walk-in: staff can extend it, withdraw it and add an email
    email: str | None  # masked
    can_renew: bool
    counter_name: str | None  # where it was filed; None for a passenger's own or a supervisor's
    counter_phone: str | None
    help_contact: str
    matches: list[ReportMatch]  # released matches still open
