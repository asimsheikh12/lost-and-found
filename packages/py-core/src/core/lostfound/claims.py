"""Online claims (CAPSTONE_ARCHITECTURE.md flow 6.4 and section 10).

A claim starts on a publicly searchable item, uses the item's current question set, and gets a
claim code at once. Staff decide every claim; nothing here approves a handover.
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.crypto import decrypt, encrypt
from core.db.models import (
    OPEN_CLAIM_STATUSES,
    Claim,
    ClaimAnswer,
    FoundItem,
    FoundItemHiddenDetail,
    FoundItemVerificationQuestion,
    LostReport,
    MatchCandidate,
    PublicAccount,
    ServiceCounter,
    StaffAccount,
    TransitOperator,
)
from core.lostfound import custody, expiry, limits, messages, reports
from core.lostfound.categories import CATEGORIES, PROOF_LABELS
from core.lostfound.codes import mask_email, new_code, normalize_code, show_code
from core.lostfound.guards import id_last4
from core.lostfound.search import collect_at, searchable, summary, with_counters
from core.lostfound.transfers import is_overdue
from core.notify.alerts import REJECTION_REASONS, closed_reason


class ClaimRefused(Exception):
    """A typed refusal the claim page explains: `code` is stable, `message` is for people."""

    def __init__(
        self,
        code: str,
        message: str,
        claim_id: uuid.UUID | None = None,
        reports: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.code, self.message, self.claim_id = code, message, claim_id
        self.reports = reports or []  # the choices, for which_report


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


async def _report_for(
    session: AsyncSession,
    item: FoundItem,
    claimant: PublicAccount,
    answer: uuid.UUID | Literal["none"] | None,
) -> uuid.UUID | None:
    """The claimant's open report this claim is for, so a handover resolves it. Never evidence. A
    report whose match with the item they were alerted about is linked without asking. Otherwise,
    and for a match staff haven't checked, a claimant with open reports on the operator is asked
    which one, and `answer` is what they said."""
    if answer == "none":
        return None
    mine = (
        select(LostReport)
        .join(ServiceCounter, ServiceCounter.transit_operator_id == LostReport.transit_operator_id)
        .where(
            ServiceCounter.id == item.current_service_counter_id,
            LostReport.reporter_id == claimant.id,
            LostReport.status == "open",
        )
    )
    matched = await session.scalar(
        mine.join(MatchCandidate, MatchCandidate.lost_report_id == LostReport.id)
        .where(
            MatchCandidate.found_item_id == item.id,
            MatchCandidate.status == "released_to_reporter",
        )
        .order_by(MatchCandidate.fused_score.desc())
        .limit(1)
    )
    if matched:
        return matched.id
    open_reports = (await session.scalars(mine.order_by(LostReport.created_at.desc()))).all()
    if not open_reports:
        return None
    if answer in {r.id for r in open_reports}:
        return answer
    raise ClaimRefused(
        "which_report",
        "Is this item for one of your lost reports?",
        reports=[
            {"id": r.id, "report_code": show_code(r.report_code), "text": r.original_text}
            for r in open_reports
        ],
    )


async def start_claim(
    session: AsyncSession,
    reference_code: str,
    claimant: PublicAccount,
    collector: str | None = None,
    report: uuid.UUID | Literal["none"] | None = None,
) -> Claim:
    """Checks run in the order of flow 6.4, under the item's row lock (the same lock a new
    question set takes), so the version can't change while the claim picks it up."""
    item = await custody.lock_item(session, reference_code, searchable())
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
    if await limits.attempts_used_up(session, claimant.id, item.id):
        raise ClaimRefused(
            "attempt_limit_reached",
            "You can't claim this item online again. If you have physical proof, such as the "
            "box, a bill or the phone itself to unlock, ask at the counter.",
        )
    claim = await _new_claim(
        session,
        item,
        claimant_id=claimant.id,
        nominated_collector_name=collector,
        lost_report_id=await _report_for(session, item, claimant, report),
    )
    await limits.pause_if_due(session, item)  # a claim with no questions counts as answered
    return claim


async def start_assisted_claim(
    session: AsyncSession,
    reference_code: str,
    staff: StaffAccount,
    visible: ColumnElement[bool],
    collector: str | None = None,
) -> Claim:
    """A claim staff run for a walk-in (flow 6.4). A pause doesn't stop it, since the person is
    at the counter and physical proof decides, but a missing item or a set still being prepared
    does. Never linked to a passenger account's view: claimant_id stays null."""
    item = await custody.lock_item(
        session,
        reference_code,
        visible
        & FoundItem.status.in_(("held", "unclaimed", "in_transit"))
        & FoundItem.missing_from_shelf_at.is_(None),
    )
    if item is None:
        raise ClaimRefused("item_unavailable", "This item can't be claimed right now.")
    if item.current_question_set_version is None:
        raise ClaimRefused(
            "questions_not_ready",
            "Questions for this item are being prepared. Try again in a minute.",
        )
    return await _new_claim(
        session, item, assisted_by_staff_id=staff.id, nominated_collector_name=collector
    )


async def _new_claim(session: AsyncSession, item: FoundItem, **who: Any) -> Claim:
    version = item.current_question_set_version
    assert version is not None  # both callers refuse an item whose set isn't ready
    has_questions = (await session.scalars(_questions(item.id, version).limit(1))).first()
    claim = Claim(
        found_item_id=item.id,
        claim_code=await new_code(session, "C", Claim.claim_code),
        question_set_version=version,
        status="awaiting_answers",
        **who,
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
    # The item first, then the claim: the order approval takes, so the two can't deadlock.
    item = await session.scalar(
        select(FoundItem)
        .join(Claim, Claim.found_item_id == FoundItem.id)
        .where(Claim.id == claim_id, Claim.claimant_id == claimant.id)
        .with_for_update(of=FoundItem)
    )
    if item is None:
        raise LookupError(claim_id)
    await _store_answers(session, await _my_claim(session, claim_id, claimant), answers)
    await limits.pause_if_due(session, item)


async def _store_answers(
    session: AsyncSession, claim: Claim, answers: dict[uuid.UUID, str | None]
) -> None:
    if claim.status != "awaiting_answers":
        raise ClaimRefused("already_answered", "The answers were already sent.")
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


async def set_collector(
    session: AsyncSession, claim_id: uuid.UUID, claimant: PublicAccount, name: str | None
) -> None:
    """The claimant names who will collect, or clears it, while the claim is open. Staff match
    that person's photo ID to the name and still check the full proof. Raises LookupError for
    someone else's claim."""
    claim = await _my_claim(session, claim_id, claimant)
    _name_collector(claim, name)
    await session.flush()


def _name_collector(claim: Claim, name: str | None) -> None:
    if claim.status not in OPEN_CLAIM_STATUSES:
        raise ClaimRefused("claim_closed", "This claim is closed.")
    claim.nominated_collector_name = name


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
    await limits.after_close(session, claim)


async def claim_for_claimant(
    session: AsyncSession, claim_id: uuid.UUID, claimant: PublicAccount, now: datetime
) -> dict[str, Any] | None:
    """The claimant's view: never verdicts, reasons, scores or the recommendation."""
    row = (
        await session.execute(
            with_counters()
            .add_columns(Claim, messages.collected_at_counter())
            .join(Claim, Claim.found_item_id == FoundItem.id)
            .where(Claim.id == claim_id, Claim.claimant_id == claimant.id)
        )
    ).first()
    if row is None:
        return None
    item, holder, destination, claim, collected = row
    help_contact = await session.scalar(
        select(TransitOperator.help_contact).where(TransitOperator.id == holder.transit_operator_id)
    )
    answers = {
        a.verification_question_id: a
        for a in await session.scalars(select(ClaimAnswer).where(ClaimAnswer.claim_id == claim.id))
    }
    questions = (await session.scalars(_questions(item.id, claim.question_set_version))).all()
    category = CATEGORIES[item.category_slug or "other"]
    is_bag = item.category_slug == "bag"
    is_open = claim.status in OPEN_CLAIM_STATUSES
    reason = None
    if claim.status == "closed_item_unavailable":
        reason = messages.why_closed(item.status, collected)
    same_item = None
    if item.duplicate_of_found_item_id and claim.status == "closed_item_unavailable":
        same_item = await session.scalar(
            select(FoundItem.reference_code).where(FoundItem.id == item.duplicate_of_found_item_id)
        )
    return {
        "id": claim.id,
        "claim_code": show_code(claim.claim_code),
        "status": claim.status,
        "item": summary(item, holder, destination, now),
        "what_to_bring": [
            "Your photo ID",
            *(label for _, label in category.proof_checklist),
            # on every bag's claim, so it says nothing about what this one holds (section 10)
            *(["If it holds a phone or laptop, be ready to unlock it"] if is_bag else []),
        ],
        "nominated_collector_name": claim.nominated_collector_name,
        "proof_requested": [PROOF_LABELS[key] for key in claim.proof_requested or []],
        "rejection_reason": REJECTION_REASONS.get(claim.rejection_reason_code or ""),
        "closed_reason": closed_reason(reason, item.disposal_method) if reason else None,
        "same_item_reference_code": same_item,  # the record that stays, for a voided duplicate
        "staff_locating": is_open and item.missing_from_shelf_at is not None,
        "delayed": is_open and is_overdue(item.transfer_sent_at, now),
        "answer_by": expiry.answer_by(claim),
        "collect_by": expiry.collect_by(claim, item),
        # for a dispute, or an item handed over to someone else
        "help_contact": help_contact
        if claim.status == "rejected" or (reason and reason != "collected_at_counter")
        else None,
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


async def claims_of(
    session: AsyncSession, claimant: PublicAccount, now: datetime
) -> list[dict[str, Any]]:
    """The claimant's claims for /me, newest first. Assisted claims have no claimant_id, so
    they never show here."""
    rows = await session.execute(
        with_counters()
        .add_columns(Claim)
        .join(Claim, Claim.found_item_id == FoundItem.id)
        .where(Claim.claimant_id == claimant.id)
        .order_by(Claim.created_at.desc())
    )
    return [
        {
            "id": claim.id,
            "claim_code": show_code(claim.claim_code),
            "status": claim.status,
            "started_at": claim.created_at,
            "item": summary(item, holder, destination, now),
        }
        for item, holder, destination, claim in rows
    ]


# --- Staff side -------------------------------------------------------------------------------


async def lookup_claim(
    session: AsyncSession, typed: str, visible: ColumnElement[bool], staff: StaffAccount
) -> tuple[uuid.UUID | None, str | None] | None:
    """(claim id, None) for a claim on an item staff can see, (None, counter name) for one on
    another counter of an operator they cover, None otherwise."""
    row = (
        await session.execute(
            select(Claim.id, ServiceCounter.display_name, visible)
            .join(FoundItem, FoundItem.id == Claim.found_item_id)
            .join(ServiceCounter, ServiceCounter.id == collect_at)
            .where(
                Claim.claim_code == normalize_code(typed),
                staff.covers(ServiceCounter.transit_operator_id),
            )
        )
    ).first()
    if row is None:
        return None
    claim_id, counter_name, can_see = row
    return (claim_id, None) if can_see else (None, counter_name)


_QUEUE_ORDER = case(
    {"likely_owner": 0, "needs_more_proof": 1, "manual_check": 2, "unlikely_owner": 3},
    value=Claim.system_recommendation,
    else_=4,  # still being judged
)


async def claim_queue(session: AsyncSession, visible: ColumnElement[bool]) -> list[dict[str, Any]]:
    """Open answered claims on items staff can see. Unlikely owners still come, at the bottom,
    because the model can be wrong."""
    rows = await session.execute(
        select(Claim, FoundItem.reference_code, FoundItem.public_summary)
        .join(FoundItem, FoundItem.id == Claim.found_item_id)
        .where(visible, Claim.status.in_(("judging_answers", "awaiting_staff_decision")))
        .order_by(_QUEUE_ORDER, Claim.answers_submitted_at)
    )
    return [
        {
            "id": claim.id,
            "claim_code": show_code(claim.claim_code),
            "status": claim.status,
            "system_recommendation": claim.system_recommendation,
            "reference_code": reference_code,
            "summary": summary_text,
            "proof_requested": bool(claim.proof_requested),
        }
        for claim, reference_code, summary_text in rows
    ]


async def staff_claim(
    session: AsyncSession, claim_id: uuid.UUID, visible: ColumnElement[bool]
) -> tuple[Claim, FoundItem, dict[str, Any]] | None:
    """The staff view. Answers, verdicts and hidden details only once the answers are in, so
    staff typing a walk-in's answers can't see them (flow 6.4, step 4)."""
    row = (
        await session.execute(
            select(Claim, FoundItem)
            .join(FoundItem, FoundItem.id == Claim.found_item_id)
            .where(Claim.id == claim_id, visible)
        )
    ).first()
    if row is None:
        return None
    claim, item = row
    account_id = claim.claimant_id or claim.walk_in_public_account_id  # a walk-in's, once recorded
    flagged = account_id is not None and bool(
        await session.scalar(
            select(PublicAccount.is_flagged_for_review).where(PublicAccount.id == account_id)
        )
    )
    answers = []
    if claim.answers_submitted_at is not None:
        rows = await session.execute(
            select(FoundItemVerificationQuestion, ClaimAnswer, FoundItemHiddenDetail)
            .join(
                FoundItemHiddenDetail,
                FoundItemHiddenDetail.id == FoundItemVerificationQuestion.hidden_detail_id,
            )
            .outerjoin(
                ClaimAnswer,
                (ClaimAnswer.verification_question_id == FoundItemVerificationQuestion.id)
                & (ClaimAnswer.claim_id == claim.id),
            )
            .where(
                FoundItemVerificationQuestion.found_item_id == item.id,
                FoundItemVerificationQuestion.question_set_version == claim.question_set_version,
            )
            .order_by(FoundItemVerificationQuestion.position)
        )
        answers = [
            {
                "question": q.question_text,
                "hidden_detail": decrypt(d.value_encrypted) if d.value_encrypted else None,
                "answer": decrypt(a.answer_encrypted) if a and a.answer_encrypted else None,
                "not_sure": bool(a and a.is_not_sure),
                "verdict": a.answer_verdict if a else None,
                "reason": decrypt(a.verdict_reason_encrypted)
                if a and a.verdict_reason_encrypted
                else None,
                "withdrawn": q.withdrawn_at is not None,
            }
            for q, a, d in rows
        ]
    category = CATEGORIES[item.category_slug or "other"]
    walk_in = None
    if claim.walk_in_public_account_id:
        walk_in = await session.scalar(
            select(PublicAccount.email).where(PublicAccount.id == claim.walk_in_public_account_id)
        )
    counter = await session.get_one(
        ServiceCounter, item.destination_service_counter_id or item.current_service_counter_id
    )
    report = claim.lost_report_id and await session.get(LostReport, claim.lost_report_id)
    to_answer = []
    if claim.assisted_by_staff_id and claim.status == "awaiting_answers":
        to_answer = [
            {"id": q.id, "text": q.question_text}
            for q in await session.scalars(_questions(item.id, claim.question_set_version))
        ]
    view = {
        "id": claim.id,
        "assisted": claim.assisted_by_staff_id is not None,
        "walk_in_account": mask_email(walk_in) if walk_in else None,
        "report_code": show_code(report.report_code) if report else None,
        "report_text": report.original_text if report else None,
        "questions_to_ask": to_answer,
        "counter_name": counter.display_name,  # where to collect, for the walk-in's slip
        "counter_phone": counter.phone,
        "collect_by": expiry.collect_by(claim, item),  # a walk-in has no page that shows it
        "claim_code": show_code(claim.claim_code),
        "status": claim.status,
        "system_recommendation": claim.system_recommendation,
        "answer_score": claim.answer_score,
        "reference_code": item.reference_code,
        "summary": item.public_summary,
        "category": category.display_name,
        "shelf_location": item.shelf_location,
        "item_status": item.status,
        "claimant_flagged": flagged,
        "nominated_collector_name": claim.nominated_collector_name,
        "answers": answers,
        "proof_checklist": [{"key": k, "label": label} for k, label in category.proof_checklist],
        "other_proof": [
            {"key": k, "label": label}
            for k, label in PROOF_LABELS.items()
            if k not in dict(category.proof_checklist)
        ],
        "proof_requested": [PROOF_LABELS[k] for k in claim.proof_requested or []],
        "rejection_reason": REJECTION_REASONS.get(claim.rejection_reason_code or ""),
        "decision_reason": claim.decision_reason,
    }
    return claim, item, view


async def _open_claim(
    session: AsyncSession, claim_id: uuid.UUID, visible: ColumnElement[bool]
) -> Claim:
    claim = await session.scalar(
        select(Claim)
        .join(FoundItem, FoundItem.id == Claim.found_item_id)
        .where(Claim.id == claim_id, visible)
        .with_for_update(of=Claim)
    )
    if claim is None:
        raise LookupError(claim_id)
    return claim


async def assisted_claim(
    session: AsyncSession, claim_id: uuid.UUID, visible: ColumnElement[bool]
) -> Claim:
    """An assisted claim staff can see, locked. Staff never type into an online claim: anyone
    who knew the owner's email could move the owner's claim on (section 5.10)."""
    claim = await _open_claim(session, claim_id, visible)
    if claim.assisted_by_staff_id is None:
        raise ClaimRefused("not_assisted", "Only a claim for a walk-in can be changed here.")
    return claim


async def submit_assisted_answers(
    session: AsyncSession,
    claim_id: uuid.UUID,
    visible: ColumnElement[bool],
    answers: dict[uuid.UUID, str | None],
) -> None:
    """The walk-in's answers, as staff typed them. Then the same judging as online."""
    await _store_answers(session, await assisted_claim(session, claim_id, visible), answers)


async def set_staff_collector(
    session: AsyncSession, claim_id: uuid.UUID, visible: ColumnElement[bool], name: str | None
) -> None:
    """Staff name who will collect for a walk-in."""
    _name_collector(await assisted_claim(session, claim_id, visible), name)
    await session.flush()


async def set_report(
    session: AsyncSession,
    claim_id: uuid.UUID,
    visible: ColumnElement[bool],
    typed: str | None,
) -> None:
    """Links the walk-in's open report to their claim by its code, so a handover resolves it, or
    unlinks it. Only a report to the operator that has the item. Never evidence that the item is
    theirs."""
    claim = await assisted_claim(session, claim_id, visible)
    if claim.status not in OPEN_CLAIM_STATUSES:
        raise ClaimRefused("claim_closed", "This claim is closed.")
    report_id = None
    if typed:
        report_id = await session.scalar(
            select(LostReport.id).where(
                LostReport.report_code == normalize_code(typed),
                LostReport.transit_operator_id
                == select(ServiceCounter.transit_operator_id)
                .join(FoundItem, FoundItem.current_service_counter_id == ServiceCounter.id)
                .where(FoundItem.id == claim.found_item_id)
                .scalar_subquery(),
                LostReport.status == "open",
            )
        )
        if report_id is None:
            raise ClaimRefused("report_not_open", f"No open report with the code {typed}.")
    claim.lost_report_id = report_id
    await session.flush()


async def record_walk_in(
    session: AsyncSession, claim_id: uuid.UUID, visible: ColumnElement[bool], account_id: uuid.UUID
) -> None:
    """The walk-in entered the code sent to their email: the account is recorded for the
    supervisor's lists and the flag rule. It never shows the claim to that account."""
    claim = await assisted_claim(session, claim_id, visible)
    claim.walk_in_public_account_id = account_id
    await session.flush()


async def decide_without_recommendation(
    session: AsyncSession, claim_id: uuid.UUID, visible: ColumnElement[bool]
) -> None:
    """The claimant is at the counter and judging is slow. Only while judging, so a claim can
    never be decided before its answers are in."""
    claim = await _open_claim(session, claim_id, visible)
    if claim.status != "judging_answers":
        raise ClaimRefused("not_judging", "This claim isn't waiting for its answers to be checked.")
    claim.status = "awaiting_staff_decision"
    claim.system_recommendation = "manual_check"
    await session.flush()


async def request_proof(
    session: AsyncSession, claim_id: uuid.UUID, visible: ColumnElement[bool], keys: list[str]
) -> None:
    """ "Come back with more proof": the claim stays open and doesn't count as an attempt. The
    collect-by date doesn't move."""
    claim = await _open_claim(session, claim_id, visible)
    if claim.status != "awaiting_staff_decision":
        raise ClaimRefused("not_awaiting_decision", "This claim isn't waiting for a decision.")
    claim.proof_requested = keys
    await session.flush()


async def reject_claim(
    session: AsyncSession,
    claim_id: uuid.UUID,
    visible: ColumnElement[bool],
    staff: StaffAccount,
    reason_code: str,
    decision_reason: str,
) -> None:
    claim = await _open_claim(session, claim_id, visible)
    if claim.status != "awaiting_staff_decision":
        raise ClaimRefused("not_awaiting_decision", "This claim isn't waiting for a decision.")
    claim.status = "rejected"
    claim.rejection_reason_code = reason_code
    claim.decision_reason = decision_reason
    claim.decided_by_staff_id = staff.id
    claim.nominated_collector_name = None
    claim.closed_at = func.now()
    await session.flush()
    await limits.after_close(session, claim)
    await messages.claim_changed(session, claim.id)


async def approve(
    session: AsyncSession,
    claim_id: uuid.UUID,
    visible: ColumnElement[bool],
    staff: StaffAccount,
    handover: dict[str, Any],
) -> None:
    """Locks the item first, the same lock every item change takes, so two staff approving at
    once can't both hand it over. Raises LookupError, or TransitionRefused from custody."""
    item = await session.scalar(
        select(FoundItem)
        .join(Claim, Claim.found_item_id == FoundItem.id)
        .where(Claim.id == claim_id, visible)
        .with_for_update(of=FoundItem)
    )
    if item is None:
        raise LookupError(claim_id)
    # Before the item leaves, which would close the report's match as unavailable. A refusal below
    # undoes it. A walk-in who also has an open online claim collected the item for that one too.
    walk_in = select(Claim.walk_in_public_account_id).where(Claim.id == claim_id).scalar_subquery()
    linked = await session.scalars(
        select(Claim.lost_report_id)
        .where(
            Claim.found_item_id == item.id,
            Claim.lost_report_id.is_not(None),
            (Claim.id == claim_id)
            | (Claim.status.in_(OPEN_CLAIM_STATUSES) & (Claim.claimant_id == walk_in)),
        )
        .distinct()
    )
    for report_id in linked.all():
        assert report_id is not None  # the query skips claims without a report
        await reports.resolve_report(session, report_id, item.id)
    await custody.approve_claim(session, item, claim_id, staff, handover)
