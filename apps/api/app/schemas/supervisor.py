import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, StringConstraints


class ItemSince(BaseModel):
    reference_code: str
    summary: str | None
    counter_name: str
    since: datetime  # missing, paused, handed in or turning unclaimed, depending on the list


class CounterLoad(BaseModel):
    counter_name: str
    held: int  # on the shelf, unclaimed ones included
    drafts: int  # waiting for review


class OverdueTransfer(BaseModel):
    reference_code: str
    summary: str | None
    counter_name: str
    destination_name: str
    sent_at: datetime
    open_claims: int  # claimants waiting for it


class FlaggedClaim(BaseModel):
    id: uuid.UUID
    claim_code: str
    status: str
    reference_code: str
    assisted: bool
    closed_at: datetime | None


class FlaggedAccount(BaseModel):
    id: uuid.UUID
    email: str  # masked
    claims: list[FlaggedClaim]  # only claims on this operator's items


class AssistedItem(BaseModel):
    reference_code: str
    summary: str | None
    claims: int


class AssistedStaff(BaseModel):
    username: str
    claims: int


class AssistedAccount(BaseModel):
    id: uuid.UUID
    email: str  # masked, so two accounts can look alike
    claims: int


class StaffViews(BaseModel):
    username: str
    day: date  # in IST
    views: int


class ApprovalAgainst(BaseModel):
    claim_id: uuid.UUID
    claim_code: str
    reference_code: str
    username: str
    recommendation: str
    decision_reason: str | None
    decided_at: datetime


class Returns(BaseModel):
    returned: int  # handed over to the owner
    median_hours: float | None  # from hand-in to handover; None when nothing was returned


class Decisions(BaseModel):
    recommendation: str | None  # None: decided before the answers were judged
    approved: int
    rejected: int


class StaffReports(BaseModel):
    username: str
    reports: int


class Alerts(BaseModel):
    sent: int  # "a possible match" messages
    not_mine: int  # answered "This isn't mine"


class FailedEmail(BaseModel):
    id: uuid.UUID
    email: str  # masked
    message: str  # which message, such as match_found
    code: str  # the claim's or report's
    reference_code: str | None  # None when it's only about a report
    error: str | None  # the error's name
    created_at: datetime


class StaffMember(BaseModel):
    id: uuid.UUID
    username: str
    role: str
    counter_name: str | None
    is_active: bool


class CounterChoice(BaseModel):
    id: uuid.UUID
    display_name: str


class StaffAccounts(BaseModel):
    staff: list[StaffMember]
    counters: list[CounterChoice]  # where new staff can work


class NewStaff(BaseModel):
    # No @, so it can never be a supervisor's email. Stored lowercased.
    username: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, to_lower=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{2,39}$"
        ),
    ]
    service_counter_id: uuid.UUID


class StaffPassword(BaseModel):
    """The only time the password is sent. The database keeps its hash."""

    username: str
    password: str


class Overview(BaseModel):
    counters: list[CounterLoad]
    overdue_transfers: list[OverdueTransfer]
    missing: list[ItemSince]
    paused: list[ItemSince]
    unclaimed: list[ItemSince]
    near_unclaimed: list[ItemSince]  # held, turning unclaimed within 7 days
    flagged_accounts: list[FlaggedAccount]
    assisted_by_item: list[AssistedItem]  # two or more walk-in claims
    assisted_by_staff: list[AssistedStaff]
    assisted_by_account: list[AssistedAccount]
    views_outside_claims: list[StaffViews]  # last 14 days
    approvals_against_recommendation: list[ApprovalAgainst]  # last 30 days
    returns: Returns  # last 30 days
    decisions_by_recommendation: list[Decisions]  # last 30 days
    reports_by_staff: list[StaffReports]  # filed for walk-ins
    alerts: Alerts  # last 30 days
    failed_emails: list[FailedEmail]  # last 30 days, at most 100
