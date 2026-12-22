import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.schemas.auth import Email
from app.schemas.items import ItemSummary
from core.db.models import (
    CollectorIdType,
    RejectionReasonCode,
)
from core.lostfound.categories import PROOF_LABELS

AnswerText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
# Blank means nobody else collects.
CollectorName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]


def _blank_is_none(name: str | None) -> str | None:
    return name or None


OptionalCollector = Annotated[CollectorName | None, AfterValidator(_blank_is_none)]


class ClaimStart(BaseModel):
    reference_code: str = Field(min_length=1, max_length=40)
    nominated_collector_name: OptionalCollector = None  # someone else will collect
    # The answer to which_report. Left out, the claimant is asked if there's something to ask.
    lost_report_id: uuid.UUID | Literal["none"] | None = None


class ReportChoice(BaseModel):
    id: uuid.UUID
    report_code: str
    text: str


class Collector(BaseModel):
    nominated_collector_name: OptionalCollector = None


class AssistedStart(BaseModel):
    nominated_collector_name: OptionalCollector = None


class WalkInCode(BaseModel):
    email: Email


class WalkInVerify(BaseModel):
    email: Email
    code: str = Field(pattern=r"^\d{6}$")


class LinkReport(BaseModel):
    report_code: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)]  # or ""


class QuestionToAsk(BaseModel):
    id: uuid.UUID
    text: str


class ClaimCreated(BaseModel):
    id: uuid.UUID


class ClaimError(BaseModel):
    code: str  # item_unavailable, claim_already_open, questions_not_ready, claims_paused, ...
    message: str
    claim_id: uuid.UUID | None = None  # the open claim, for claim_already_open
    reports: list[ReportChoice] = []  # the claimant's open reports, for which_report


class ClaimErrorResponse(BaseModel):
    detail: ClaimError


class AnswerIn(BaseModel):
    question_id: uuid.UUID
    answer: AnswerText | None  # None means "Not sure"


class AnswersIn(BaseModel):
    answers: list[AnswerIn] = Field(max_length=10)


class ClaimQuestion(BaseModel):
    id: uuid.UUID
    text: str
    answer: str | None
    not_sure: bool


class PassengerClaim(BaseModel):
    """Everything a claimant may see. Never verdicts, reasons, scores or the recommendation."""

    id: uuid.UUID
    claim_code: str
    status: str
    item: ItemSummary
    what_to_bring: list[str]
    nominated_collector_name: str | None
    questions: list[ClaimQuestion]
    proof_requested: list[str]  # "Come back with more proof", in plain words
    rejection_reason: str | None
    help_contact: str | None  # for a dispute, once rejected or handed over to someone else
    closed_reason: str | None  # why it closed when the item left: handed over, disposed, voided
    same_item_reference_code: str | None  # a voided duplicate: the record that stays
    staff_locating: bool  # the item is marked missing from its shelf
    delayed: bool  # the item's transfer is overdue
    answer_by: datetime | None  # then an unanswered claim closes
    collect_by: datetime | None  # then a claim nobody collected closes; None while they can't


class MyClaim(BaseModel):
    """One line on /me."""

    id: uuid.UUID
    claim_code: str
    status: str
    started_at: datetime
    item: ItemSummary


def _known_proof(keys: list[str]) -> list[str]:
    unknown = set(keys) - set(PROOF_LABELS)
    if unknown:
        raise ValueError(f"unknown proof items: {sorted(unknown)}")
    return keys


ProofKeys = Annotated[list[str], AfterValidator(_known_proof), Field(max_length=20)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ClaimLookup(BaseModel):
    claim_id: uuid.UUID | None  # a claim on an item you can see
    counter_name: str | None  # a claim on another counter's item: send the person there


class QueuedClaim(BaseModel):
    id: uuid.UUID
    claim_code: str
    status: str
    system_recommendation: str | None
    reference_code: str
    summary: str | None
    proof_requested: bool


class StaffAnswer(BaseModel):
    question: str
    hidden_detail: str | None
    answer: str | None
    not_sure: bool
    verdict: str | None
    reason: str | None
    withdrawn: bool  # gave its answer away: not counted


class ProofItem(BaseModel):
    key: str
    label: str


class StaffClaim(BaseModel):
    id: uuid.UUID
    assisted: bool  # a claim staff run for a walk-in
    walk_in_account: str | None  # masked email, once the walk-in entered a code
    report_code: str | None  # the lost report a handover resolves
    report_text: str | None
    questions_to_ask: list[QuestionToAsk]  # an assisted claim waiting for answers: read them out
    counter_name: str  # where to collect: the destination while in transit
    counter_phone: str
    collect_by: datetime | None  # then the claim closes if nobody came; None while they can't
    claim_code: str
    status: str
    system_recommendation: str | None
    answer_score: float | None
    reference_code: str
    summary: str | None
    category: str
    shelf_location: str | None
    item_status: str
    claimant_flagged: bool
    nominated_collector_name: str | None
    answers: list[StaffAnswer]  # empty until the answers are in
    proof_checklist: list[ProofItem]
    other_proof: list[ProofItem]  # other categories', for valuables inside
    proof_requested: list[str]
    rejection_reason: str | None
    decision_reason: str | None
    collector_name: str | None  # who it was handed to, until the purge
    check_failing: bool  # the model call failed at least once: staff needn't wait for it


class RequestProof(BaseModel):
    proof_requested: Annotated[ProofKeys, Field(min_length=1)]


class Approve(BaseModel):
    decision: Literal["approve"]
    decision_reason: Reason
    collector_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    collector_id_type: CollectorIdType
    collector_id_last4: str = Field(pattern=r"^\d{4}$")  # never the full ID number
    proof_items_checked: ProofKeys


class Reject(BaseModel):
    decision: Literal["reject"]
    rejection_reason_code: RejectionReasonCode
    decision_reason: Reason  # staff only


Decision = Annotated[Approve | Reject, Field(discriminator="decision")]
