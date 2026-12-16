import uuid
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.items import ItemSummary

AnswerText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ClaimStart(BaseModel):
    reference_code: str = Field(min_length=1, max_length=40)


class ClaimCreated(BaseModel):
    id: uuid.UUID


class ClaimError(BaseModel):
    code: str  # item_unavailable, claim_already_open, questions_not_ready, claims_paused, ...
    message: str
    claim_id: uuid.UUID | None = None  # the open claim, for claim_already_open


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
    questions: list[ClaimQuestion]
