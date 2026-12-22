"""Judging claim answers (CAPSTONE_ARCHITECTURE.md section 10).

Code checks "Not sure" answers and exact details, the model judges the rest, and code turns the
verdicts into a score and a recommendation. Staff decide; the recommendation is advice. Hidden
details and answers reach the model only here, inside a worker job.
"""

import logging
import re
import uuid
from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.crypto import decrypt, encrypt
from core.db.models import (
    Claim,
    ClaimAnswer,
    FoundItem,
    FoundItemHiddenDetail,
    FoundItemVerificationQuestion,
)
from core.llm import get_chat_model
from core.lostfound import messages
from core.lostfound.categories import CATEGORIES
from core.lostfound.guards import as_data
from core.lostfound.intake import TryAgainLater
from core.prompts import load_prompt
from core.tracing import private_step

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3  # then staff get the claim as a manual check
EXACT_KINDS = ("serial_number", "id_number_last4")  # compared in code, never by the model
Verdict = Literal["correct", "partly_correct", "incorrect"]
_POINTS = {"correct": 1.0, "partly_correct": 0.5, "incorrect": 0.0}


class _Judged(BaseModel):
    reason: str = Field(min_length=1, max_length=300)
    verdict: Verdict


class _Verdicts(BaseModel):
    verdicts: list[_Judged]


@dataclass
class Judged:
    detail_kind: str
    verdict: Verdict
    reason: str
    is_not_sure: bool = False


def _plain(text: str) -> str:
    return re.sub(r"[\s\-]", "", text).lower()


def recommend(judged: list[Judged], min_correct: int) -> tuple[float | None, str]:
    """(answer_score, system_recommendation) for the answers to questions not withdrawn.
    Exact details weigh 2, or 1 for "Not sure": few owners know their serial number, and a wrong
    one says more than none. likely_owner also needs the category's number of fully correct
    answers, even when the item has fewer questions: one common detail is easy to guess."""
    if not judged:
        return None, "manual_check"
    weights = [2 if j.detail_kind in EXACT_KINDS and not j.is_not_sure else 1 for j in judged]
    score = sum(w * _POINTS[j.verdict] for w, j in zip(weights, judged, strict=True)) / sum(weights)
    correct = sum(j.verdict == "correct" for j in judged)
    if score >= 0.75 and correct >= min_correct:
        return score, "likely_owner"
    if score >= 0.4:
        return score, "needs_more_proof"
    return score, "unlikely_owner"


async def _ask_model(sets: list[tuple[str, str, str]]) -> list[_Judged]:
    model = get_chat_model().bind(response_format={"type": "json_object"}, temperature=0)
    listed = "\n".join(
        f"{i}. Question: {q}\n   True detail: {truth}\n   Claimant's answer: {as_data('answer', a)}"
        for i, (q, truth, a) in enumerate(sets, 1)
    )
    with private_step("judge-answers", "generation") as record:
        reply = await model.ainvoke(
            [
                SystemMessage(load_prompt("verify_judge_answer")),
                HumanMessage(f"Number of sets: {len(sets)}\n{listed}"),
            ]
        )
        record(reply)
        verdicts = _Verdicts.model_validate_json(reply.text).verdicts
        if len(verdicts) != len(sets):
            raise ValueError("one verdict per answer expected")
        return verdicts


async def judge_claim_answers(session: AsyncSession, claim_id: uuid.UUID) -> None:
    """Writes verdicts, score and recommendation, and moves the claim to staff. Raises
    TryAgainLater after a failed model call with attempts left. Does nothing if the claim
    was already judged, or staff chose to decide without waiting."""
    claim = await session.get(Claim, claim_id)
    if claim is None or claim.status != "judging_answers":
        return
    item = await session.get_one(FoundItem, claim.found_item_id)
    on_shelf = item.status in ("held", "unclaimed")
    rows = (
        await session.execute(
            select(ClaimAnswer, FoundItemVerificationQuestion, FoundItemHiddenDetail)
            .join(
                FoundItemVerificationQuestion,
                FoundItemVerificationQuestion.id == ClaimAnswer.verification_question_id,
            )
            .join(
                FoundItemHiddenDetail,
                FoundItemHiddenDetail.id == FoundItemVerificationQuestion.hidden_detail_id,
            )
            .where(
                ClaimAnswer.claim_id == claim_id,
                # a withdrawn question gave its answer away, so its answer doesn't count
                FoundItemVerificationQuestion.withdrawn_at.is_(None),
            )
            .order_by(FoundItemVerificationQuestion.position)
        )
    ).all()

    judged: dict[uuid.UUID, Judged] = {}
    to_model = []
    for answer, question, detail in rows:
        truth = decrypt(detail.value_encrypted) if detail.value_encrypted else ""
        given = decrypt(answer.answer_encrypted) if answer.answer_encrypted else ""
        if answer.is_not_sure or not given:
            judged[answer.id] = Judged(
                detail.detail_kind, "incorrect", "Answered Not sure.", is_not_sure=True
            )
        elif detail.detail_kind in EXACT_KINDS:
            same = _plain(given) == _plain(truth)
            reason = "Matches exactly." if same else "Doesn't match."
            judged[answer.id] = Judged(
                detail.detail_kind, "correct" if same else "incorrect", reason
            )
        else:
            to_model.append((answer, detail.detail_kind, (question.question_text, truth, given)))

    try:
        verdicts = []
        if to_model:
            with private_step("judge-claim", claim_id=str(claim_id)):
                verdicts = await _ask_model([s for _, _, s in to_model])
    except Exception as e:  # timeout, rate limit, invalid answer
        log.warning("judging failed for %s: %s", claim_id, type(e).__name__)  # no content
        attempts = claim.judging_failed_attempts + 1
        if attempts < MAX_ATTEMPTS:
            await session.execute(
                update(Claim)
                .where(Claim.id == claim_id, Claim.status == "judging_answers")
                .values(judging_failed_attempts=attempts)
            )
            await session.commit()
            raise TryAgainLater(60 * attempts) from e
        await _to_staff(session, claim.id, on_shelf, None, "manual_check", failed=True)
        return
    for (answer, kind, _), v in zip(to_model, verdicts, strict=True):
        judged[answer.id] = Judged(kind, v.verdict, v.reason)

    min_correct = CATEGORIES[item.category_slug or "other"].min_details_for_likely_owner
    score, recommendation = recommend(list(judged.values()), min_correct)
    if await _to_staff(session, claim.id, on_shelf, score, recommendation):
        for answer, _, _ in rows:
            if j := judged.get(answer.id):
                answer.answer_verdict = j.verdict
                answer.verdict_reason_encrypted = encrypt(j.reason)
        await session.flush()


async def _to_staff(
    session: AsyncSession,
    claim_id: uuid.UUID,
    on_shelf: bool,
    score: float | None,
    recommendation: str,
    failed: bool = False,
) -> bool:
    """judging_answers -> awaiting_staff_decision. False if another run or staff got there
    first. The collection clock starts now if the item is on a shelf (not in transit)."""
    values = {
        "status": "awaiting_staff_decision",
        "answer_score": score,
        "system_recommendation": recommendation,
    }
    if on_shelf:
        values["ready_for_collection_at"] = func.coalesce(Claim.ready_for_collection_at, func.now())
    if failed:
        values["judging_failed_attempts"] = Claim.judging_failed_attempts + 1
    moved = await session.scalar(
        update(Claim)
        .where(Claim.id == claim_id, Claim.status == "judging_answers")
        .values(values)
        .returning(Claim.id)
    )
    if moved is None:
        return False
    await messages.claim_changed(session, claim_id)
    return True
