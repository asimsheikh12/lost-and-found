import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from core.db.models import (
    AccessEvent,
    Claim,
    ClaimAnswer,
    FoundItemHiddenDetail,
    FoundItemVerificationQuestion,
    Notification,
    PublicAccount,
)
from tests.factories import add, counter, held_item, operator, staff


async def item_with_question(db_session, rck, rajiv):
    item = await add(db_session, held_item(rck, rajiv, category_slug="phone"))
    detail = await add(
        db_session, FoundItemHiddenDetail(found_item_id=item.id, detail_kind="lock_screen")
    )
    question = await add(
        db_session,
        FoundItemVerificationQuestion(
            found_item_id=item.id,
            question_set_version=1,
            hidden_detail_id=detail.id,
            question_text="Describe its lock screen.",
            source="template",
            position=1,
        ),
    )
    return item, question


@pytest.fixture
async def world(db_session):
    op = await add(db_session, operator())
    rck = await add(db_session, counter(op, "RCK-1"))
    rajiv = await add(db_session, staff(op, "counter_staff", rck.id))
    item, question = await item_with_question(db_session, rck, rajiv)
    other_item, other_question = await item_with_question(db_session, rck, rajiv)
    return SimpleNamespace(
        rajiv=rajiv,
        asha=await add(db_session, PublicAccount(email="asha@example.com")),
        item=item,
        question=question,
        other_item=other_item,
        other_question=other_question,
    )


def claim(w, **kwargs) -> Claim:
    """A valid online claim by Asha, unless kwargs change it."""
    fields = {
        "found_item_id": w.item.id,
        "claimant_id": w.asha.id,
        "claim_code": f"C{uuid.uuid4().hex[:6].upper()}",
        "question_set_version": 1,
        "status": "awaiting_answers",
    } | kwargs
    return Claim(**fields)


def approved(w) -> dict:
    return {
        "status": "approved",
        "decided_by_staff_id": w.rajiv.id,
        "proof_items_checked": ["unlocked_in_front_of_staff"],
        "collector_name": "Asha Verma",
        "collector_id_type": "aadhaar",
        "collector_id_last4": "4321",
        "closed_at": func.now(),
    }


def rejected(w) -> dict:
    return {
        "status": "rejected",
        "rejection_reason_code": "proof_did_not_match",
        "decided_by_staff_id": w.rajiv.id,
        "closed_at": func.now(),
    }


async def test_valid_claims(db_session, world):
    await add(db_session, claim(world))
    walk_in = {
        "claimant_id": None,
        "assisted_by_staff_id": world.rajiv.id,
        "walk_in_public_account_id": world.asha.id,
        "status": "awaiting_staff_decision",
    }
    await add(db_session, claim(world, **walk_in))
    await add(db_session, claim(world, **rejected(world)))
    await add(db_session, claim(world, **approved(world)))


# Each case starts from a valid claim and breaks exactly one rule.
BROKEN_CLAIMS = [
    (lambda w: {"claimant_id": None}, "claimant_or_assisting_staff"),
    (lambda w: {"assisted_by_staff_id": w.rajiv.id}, "claimant_or_assisting_staff"),
    (lambda w: {"walk_in_public_account_id": w.asha.id}, "walk_in_only_when_assisted"),
    (lambda w: rejected(w) | {"rejection_reason_code": None}, "rejection_reason_when_rejected"),
    (lambda w: {"rejection_reason_code": "no_photo_id"}, "rejection_reason_when_rejected"),
    (lambda w: approved(w) | {"decided_by_staff_id": None}, "decided_by_staff_when_decided"),
    (lambda w: approved(w) | {"proof_items_checked": None}, "proof_checked_when_approved"),
    (lambda w: {"collector_name": "Asha Verma"}, "collector_only_when_approved"),
    (lambda w: approved(w) | {"collector_id_last4": "123412341234"}, "collector_id_last4_length"),
    (lambda w: {"status": "withdrawn"}, "closed_at_when_final"),
    (lambda w: {"closed_at": func.now()}, "closed_at_when_final"),
    (lambda w: {"status": "lost", "closed_at": func.now()}, "status"),
    (lambda w: {"system_recommendation": "probably_owner"}, "system_recommendation"),
    (lambda w: approved(w) | {"collector_id_type": "ration_card"}, "collector_id_type"),
]


@pytest.mark.parametrize(("overrides", "constraint"), BROKEN_CLAIMS)
async def test_broken_claims_are_refused(db_session, world, overrides, constraint):
    with pytest.raises(IntegrityError, match=f"ck_claims_{constraint}"):
        await add(db_session, claim(world, **overrides(world)))


async def test_one_open_online_claim_per_person_per_item(db_session, world):
    await add(db_session, claim(world, status="withdrawn", closed_at=func.now()))
    await add(db_session, claim(world))
    # A staff-assisted claim can sit alongside the open online claim (section 5.10).
    await add(db_session, claim(world, claimant_id=None, assisted_by_staff_id=world.rajiv.id))
    with pytest.raises(IntegrityError, match="uq_claims_claimant_id_found_item_id_open"):
        await add(db_session, claim(world))


async def test_one_handover_per_item(db_session, world):
    await add(db_session, claim(world, **approved(world)))
    other_person = await add(db_session, PublicAccount(email="ravi@example.com"))
    with pytest.raises(IntegrityError, match="uq_claims_found_item_id_approved"):
        await add(db_session, claim(world, claimant_id=other_person.id, **approved(world)))


def answer(c: Claim, found_item_id, question, **kwargs) -> ClaimAnswer:
    fields = {
        "claim_id": c.id,
        "found_item_id": found_item_id,
        "verification_question_id": question.id,
        "answer_encrypted": b"ciphertext",
    } | kwargs
    return ClaimAnswer(**fields)


@pytest.mark.parametrize(
    ("answer_item", "answer_question", "constraint"),
    [
        ("item", "other_question", "fk_claim_answers_verification_question"),
        ("other_item", "other_question", "fk_claim_answers_claim"),
    ],
)
async def test_an_answer_is_about_its_claims_own_item(
    db_session, world, answer_item, answer_question, constraint
):
    c = await add(db_session, claim(world))
    await add(db_session, answer(c, world.item.id, world.question))
    item_id = getattr(world, answer_item).id
    with pytest.raises(IntegrityError, match=constraint):
        await add(db_session, answer(c, item_id, getattr(world, answer_question)))


async def test_one_answer_per_question_and_not_sure_is_empty(db_session, world):
    c = await add(db_session, claim(world))
    await add(
        db_session,
        answer(c, world.item.id, world.question, answer_encrypted=None, is_not_sure=True),
    )
    with pytest.raises(IntegrityError, match="uq_claim_answers_claim_id_verification_question_id"):
        await add(db_session, answer(c, world.item.id, world.question))


async def test_not_sure_carries_no_answer(db_session, world):
    c = await add(db_session, claim(world))
    with pytest.raises(IntegrityError, match="ck_claim_answers_not_sure_is_empty"):
        await add(db_session, answer(c, world.item.id, world.question, is_not_sure=True))


def notification(w, c: Claim, **kwargs) -> Notification:
    fields = {
        "public_account_id": w.asha.id,
        "channel": "in_app",
        "message_template": "claim_update",
        "template_data": {"status": "awaiting_staff_decision"},
        "claim_id": c.id,
        "dedupe_key": f"claim_update:{c.id}:awaiting_staff_decision",
        "delivery_status": "pending",
    } | kwargs
    return Notification(**fields)


async def test_notifications(db_session, world):
    c = await add(db_session, claim(world))
    await add(db_session, notification(world, c, read_at=func.now()))
    await add(db_session, notification(world, c, channel="email"))  # same key, other channel
    with pytest.raises(IntegrityError, match="uq_notifications_dedupe_key_channel"):
        await add(db_session, notification(world, c))


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        (lambda c: {"claim_id": None}, "about_exactly_one_record"),
        (lambda c: {"lost_report_id": uuid.uuid4()}, "about_exactly_one_record"),
        (lambda c: {"channel": "email", "read_at": func.now()}, "read_only_in_app"),
        (lambda c: {"message_template": "promo"}, "message_template"),
    ],
)
async def test_broken_notifications_are_refused(db_session, world, overrides, constraint):
    c = await add(db_session, claim(world))
    with pytest.raises(IntegrityError, match=f"ck_notifications_{constraint}"):
        await add(db_session, notification(world, c, **overrides(c)))


async def test_access_events_only_allow_blanking_the_ip_address(db_session, world):
    event = await add(
        db_session,
        AccessEvent(
            staff_account_id=world.rajiv.id,
            action="viewed_photo",
            found_item_id=world.item.id,
            ip_address="10.0.0.7",
        ),
    )
    this_event = AccessEvent.id == event.id
    await db_session.execute(update(AccessEvent).where(this_event).values(ip_address=None))

    for statement in (
        update(AccessEvent).where(this_event).values(ip_address="10.0.0.8"),
        update(AccessEvent).where(this_event).values(action="viewed_hidden_details"),
        delete(AccessEvent).where(this_event),
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            async with db_session.begin_nested():
                await db_session.execute(statement)
