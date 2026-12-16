"""Online claims (CAPSTONE_ARCHITECTURE.md flow 6.4 and section 10).

A claim starts on a publicly searchable item, uses the item's current question set, and gets a
claim code at once. Staff decide every claim; nothing here approves a handover.
"""

import secrets
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.crypto import decrypt, encrypt
from core.db.models import (
    OPEN_CLAIM_STATUSES,
    Claim,
    ClaimAnswer,
    FoundItem,
    FoundItemHiddenDetail,
    FoundItemVerificationQuestion,
    PublicAccount,
)
from core.lostfound import custody
from core.lostfound.categories import CATEGORIES
from core.lostfound.guards import id_last4
from core.lostfound.search import PUBLIC_STATUSES, summary, with_counters

_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0, O, 1, I or L


class ClaimRefused(Exception):
    """A typed refusal the claim page explains: `code` is stable, `message` is for people."""

    def __init__(self, code: str, message: str, claim_id: uuid.UUID | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.claim_id = code, message, claim_id


def show_code(code: str) -> str:
    """CK7Q3MP -> C-K7Q-3MP."""
    return f"{code[0]}-{code[1:4]}-{code[4:]}"


async def _new_claim_code(session: AsyncSession) -> str:
    while True:  # about 900 million codes, so a retry is rare
        code = "C" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))
        if await session.scalar(select(Claim.id).where(Claim.claim_code == code)) is None:
            return code


def _questions(item_id: uuid.UUID, version: int):
    return (
        select(FoundItemVerificationQuestion)
        .where(
            FoundItemVerificationQuestion.found_item_id == item_id,
            FoundItemVerificationQuestion.question_set_version == version,
            FoundItemVerificationQuestion.withdrawn_at.is_(None),
        )
        .order_by(FoundItemVerificationQuestion.position)
    )


async def start_claim(session: AsyncSession, reference_code: str, claimant: PublicAccount) -> Claim:
    """Checks run in the order of flow 6.4, under the item's row lock (the same lock a new
    question set takes), so the version can't change while the claim picks it up."""
    item = await custody.lock_item(session, reference_code, FoundItem.status.in_(PUBLIC_STATUSES))
    if item is None:
        raise ClaimRefused("item_unavailable", "This item can't be claimed online any more.")
    open_claim = await session.scalar(
        select(Claim.id).where(
            Claim.claimant_id == claimant.id,
            Claim.found_item_id == item.id,
            Claim.status.in_(OPEN_CLAIM_STATUSES),
        )
    )
    if open_claim:
        raise ClaimRefused(
            "claim_already_open", "You already have a claim on this item.", open_claim
        )
    version = item.current_question_set_version
    if version is None:
        raise ClaimRefused(
            "questions_not_ready",
            "Questions for this item are being prepared. Try again in a minute.",
        )
    if item.claims_paused_at is not None:
        raise ClaimRefused(
            "claims_paused", "Online claims on this item are paused. Please ask at the counter."
        )
    # shortcut: no attempt limits yet; limits.py adds them (section 16) later in milestone 3.
    has_questions = (await session.scalars(_questions(item.id, version).limit(1))).first()
    claim = Claim(
        found_item_id=item.id,
        claimant_id=claimant.id,
        claim_code=await _new_claim_code(session),
        question_set_version=version,
        status="awaiting_answers",
    )
    if has_questions is None:  # nothing to answer: staff decide on the physical proof
        claim.status = "awaiting_staff_decision"
        claim.system_recommendation = "manual_check"
        claim.answers_submitted_at = func.now()
        if item.status in ("held", "unclaimed"):
            claim.ready_for_collection_at = func.now()
    session.add(claim)
    await session.flush()
    return claim


async def _my_claim(session: AsyncSession, claim_id: uuid.UUID, claimant: PublicAccount) -> Claim:
    claim = await session.scalar(
        select(Claim)
        .where(Claim.id == claim_id, Claim.claimant_id == claimant.id)
        .with_for_update()
    )
    if claim is None:
        raise LookupError(claim_id)
    return claim


def _stored(answer: str | None, detail_kind: str) -> bytes | None:
    """None for "Not sure". A full ID number someone types is cut to its last 4 digits."""
    if answer is None:
        return None
    return encrypt(id_last4(answer) if detail_kind == "id_number_last4" else answer)


async def submit_answers(
    session: AsyncSession,
    claim_id: uuid.UUID,
    claimant: PublicAccount,
    answers: dict[uuid.UUID, str | None],
) -> None:
    """Stores one answer per question (None for "Not sure") and moves the claim to judging.
    Raises LookupError for someone else's claim."""
    claim = await _my_claim(session, claim_id, claimant)
    if claim.status != "awaiting_answers":
        raise ClaimRefused("already_answered", "Your answers were already sent.")
    kinds = dict(
        (
            await session.execute(
                _questions(claim.found_item_id, claim.question_set_version)
                .join(FoundItemHiddenDetail)
                .with_only_columns(
                    FoundItemVerificationQuestion.id, FoundItemHiddenDetail.detail_kind
                )
            )
        ).all()
    )
    if set(answers) != set(kinds):
        raise ClaimRefused("answer_every_question", "Answer every question, or choose Not sure.")
    session.add_all(
        ClaimAnswer(
            claim_id=claim.id,
            found_item_id=claim.found_item_id,
            verification_question_id=question_id,
            answer_encrypted=_stored(answer, kinds[question_id]),
            is_not_sure=answer is None,
        )
        for question_id, answer in answers.items()
    )
    claim.status = "judging_answers"
    claim.answers_submitted_at = func.now()
    await session.flush()


async def withdraw_claim(
    session: AsyncSession, claim_id: uuid.UUID, claimant: PublicAccount
) -> None:
    """Only before answering. Raises LookupError for someone else's claim."""
    claim = await _my_claim(session, claim_id, claimant)
    if claim.status != "awaiting_answers":
        raise ClaimRefused("already_answered", "A claim can only be withdrawn before answering.")
    claim.status = "withdrawn"
    claim.closed_at = func.now()
    await session.flush()


async def claim_for_claimant(
    session: AsyncSession, claim_id: uuid.UUID, claimant: PublicAccount, now: datetime
) -> dict[str, Any] | None:
    """The claimant's view: never verdicts, reasons, scores or the recommendation."""
    row = (
        await session.execute(
            with_counters()
            .add_columns(Claim)
            .join(Claim, Claim.found_item_id == FoundItem.id)
            .where(Claim.id == claim_id, Claim.claimant_id == claimant.id)
        )
    ).first()
    if row is None:
        return None
    item, holder, destination, claim = row
    answers = {
        a.verification_question_id: a
        for a in await session.scalars(select(ClaimAnswer).where(ClaimAnswer.claim_id == claim.id))
    }
    questions = (await session.scalars(_questions(item.id, claim.question_set_version))).all()
    category = CATEGORIES[item.category_slug or "other"]
    return {
        "id": claim.id,
        "claim_code": show_code(claim.claim_code),
        "status": claim.status,
        "item": summary(item, holder, destination, now),
        "what_to_bring": ["Your photo ID", *(label for _, label in category.proof_checklist)],
        "questions": [
            {
                "id": q.id,
                "text": q.question_text,
                "answer": decrypt(a.answer_encrypted)
                if (a := answers.get(q.id)) and a.answer_encrypted
                else None,
                "not_sure": bool(a and a.is_not_sure),
            }
            for q in questions
        ],
    }
