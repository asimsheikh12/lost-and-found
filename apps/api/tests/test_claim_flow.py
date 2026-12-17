from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from app.auth import start_session
from core.crypto import decrypt, encrypt
from core.db.models import (
    Claim,
    ClaimAnswer,
    FoundItem,
    FoundItemHiddenDetail,
    FoundItemVerificationQuestion,
    PublicAccount,
)
from core.lostfound import custody
from tests import factories

PASSENGER_FIELDS = {
    "id", "claim_code", "status", "item", "what_to_bring", "questions",
    "proof_requested", "rejection_reason", "help_contact", "closed_reason",
    "same_item_reference_code", "staff_locating", "delayed", "nominated_collector_name",
    "answer_by", "collect_by",
}  # fmt: skip


async def sign_in(client, db_session, redis, email):
    account = await factories.add(db_session, PublicAccount(email=email, is_email_verified=True))
    await db_session.commit()  # a refused request rolls back, and must not take the account along
    client.cookies["session"] = await start_session(redis, account, timedelta(hours=1))
    return account


@pytest.fixture
async def passenger(client, db_session, redis):
    return await sign_in(client, db_session, redis, "asha@example.com")


@pytest.fixture
async def item(db_session):
    """A held wallet with two questions in its current set."""
    op = await factories.add(db_session, factories.operator())
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))
    held = await factories.add(
        db_session,
        factories.held_item(
            counter, staff, category_slug="wallet", current_question_set_version=None
        ),
    )
    details = [
        await factories.add(
            db_session,
            FoundItemHiddenDetail(found_item_id=held.id, detail_kind=k, value_encrypted=encrypt(v)),
        )
        for k, v in [("written_name", "Priya Sharma"), ("contents", "a metro card")]
    ]
    await custody.publish_question_set(
        db_session,
        held.id,
        1,
        [
            (details[0].id, "What name is written on it?", "generated"),
            (details[1].id, "What was inside it?", "generated"),
        ],
    )
    return held


async def question_ids(db_session, item):
    return list(
        await db_session.scalars(
            select(FoundItemVerificationQuestion.id)
            .where(FoundItemVerificationQuestion.found_item_id == item.id)
            .order_by(FoundItemVerificationQuestion.position)
        )
    )


async def start(client, item):
    return await client.post("/claims", json={"reference_code": item.reference_code})


async def test_a_claim_starts_with_its_code_and_questions(client, item, passenger):
    response = await start(client, item)
    assert response.status_code == 201

    claim = (await client.get(f"/claims/{response.json()['id']}")).json()

    assert set(claim) == PASSENGER_FIELDS  # no verdicts, scores or recommendation
    assert claim["status"] == "awaiting_answers"
    assert len(claim["claim_code"]) == 9 and claim["claim_code"][:2] == "C-"
    assert [q["text"] for q in claim["questions"]] == [
        "What name is written on it?",
        "What was inside it?",
    ]
    assert claim["what_to_bring"][0] == "Your photo ID"
    assert claim["item"]["reference_code"] == item.reference_code


@pytest.mark.parametrize(("category", "told"), [("bag", True), ("wallet", False)])
async def test_every_bag_claim_says_to_be_ready_to_unlock_a_device(
    client, db_session, item, passenger, category, told
):
    """This bag holds only a metro card: the line must not depend on what's inside."""
    item.category_slug = category
    await db_session.commit()
    claim_id = (await start(client, item)).json()["id"]

    things = (await client.get(f"/claims/{claim_id}")).json()["what_to_bring"]

    assert ("If it holds a phone or laptop, be ready to unlock it" in things) is told


async def test_a_second_claim_points_to_the_open_one(client, item, passenger):
    first = (await start(client, item)).json()["id"]

    response = await start(client, item)

    assert response.status_code == 409
    assert response.json()["detail"] | {"message": ""} == {
        "code": "claim_already_open",
        "message": "",
        "claim_id": first,
        "reports": [],
    }


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"current_question_set_version": None}, "questions_not_ready"),
        ({"claims_paused_at": func.now()}, "claims_paused"),
        ({"status": "returned_to_owner"}, "item_unavailable"),
    ],
)
async def test_refusals_are_typed(client, db_session, item, passenger, change, code):
    await db_session.execute(update(FoundItem).where(FoundItem.id == item.id).values(change))

    response = await start(client, item)

    assert response.status_code == 409 and response.json()["detail"]["code"] == code


async def test_an_item_with_no_questions_goes_straight_to_staff(
    client, db_session, item, passenger
):
    await db_session.execute(
        update(FoundItemVerificationQuestion)
        .where(FoundItemVerificationQuestion.found_item_id == item.id)
        .values(withdrawn_at=func.now())
    )

    claim_id = (await start(client, item)).json()["id"]

    claim = await db_session.get(Claim, claim_id)
    assert (claim.status, claim.system_recommendation) == (
        "awaiting_staff_decision",
        "manual_check",
    )
    assert claim.answers_submitted_at is not None and claim.ready_for_collection_at is not None


async def test_answers_are_stored_encrypted_with_not_sure(
    client, db_session, item, passenger, queue
):
    claim_id = (await start(client, item)).json()["id"]
    name_q, inside_q = await question_ids(db_session, item)
    url = f"/claims/{claim_id}/answers"

    only_one = {"answers": [{"question_id": str(name_q), "answer": "Priya"}]}
    assert (await client.post(url, json=only_one)).json()["detail"][
        "code"
    ] == "answer_every_question"

    both = {
        "answers": [
            {"question_id": str(name_q), "answer": " Priya Sharma "},
            {"question_id": str(inside_q), "answer": None},
        ]
    }
    assert (await client.post(url, json=both)).status_code == 204
    assert (await client.post(url, json=both)).json()["detail"]["code"] == "already_answered"

    claim = await db_session.get(Claim, claim_id)
    assert claim.status == "judging_answers" and claim.answers_submitted_at is not None
    assert queue.jobs == [("judge_claim_answers", (claim_id,), {})]
    rows = {
        a.verification_question_id: a
        for a in await db_session.scalars(
            select(ClaimAnswer).where(ClaimAnswer.claim_id == claim.id)
        )
    }
    assert decrypt(rows[name_q].answer_encrypted) == "Priya Sharma"
    assert rows[inside_q].is_not_sure and rows[inside_q].answer_encrypted is None
    shown = (await client.get(f"/claims/{claim_id}")).json()["questions"]
    assert [(q["answer"], q["not_sure"]) for q in shown] == [("Priya Sharma", False), (None, True)]


async def test_a_claim_can_be_withdrawn_only_before_answering(client, db_session, item, passenger):
    claim_id = (await start(client, item)).json()["id"]

    assert (await client.post(f"/claims/{claim_id}/withdraw")).status_code == 204

    claim = await db_session.get(Claim, claim_id)
    assert claim.status == "withdrawn" and claim.closed_at is not None
    assert (await client.post(f"/claims/{claim_id}/withdraw")).status_code == 409


async def test_nobody_else_can_see_or_touch_a_claim(client, db_session, redis, item, passenger):
    claim_id = (await start(client, item)).json()["id"]
    await sign_in(client, db_session, redis, "someone@example.com")

    assert (await client.get(f"/claims/{claim_id}")).status_code == 404
    assert (
        await client.post(f"/claims/{claim_id}/answers", json={"answers": []})
    ).status_code == 404
    assert (await client.post(f"/claims/{claim_id}/withdraw")).status_code == 404


async def test_signing_in_is_required(client, item):
    assert (await start(client, item)).status_code == 401
    assert (await client.get("/claims/mine")).status_code == 401


async def test_my_claims_lists_only_mine_newest_first(client, db_session, redis, item, passenger):
    first = (await start(client, item)).json()["id"]
    await client.post(f"/claims/{first}/withdraw")
    second = (await start(client, item)).json()["id"]
    await db_session.execute(  # both claims share one transaction clock in tests
        update(Claim).where(Claim.id == first).values(created_at=func.now() - timedelta(days=1))
    )
    mine = (await client.get("/claims/mine")).json()

    assert [(c["id"], c["status"]) for c in mine] == [
        (second, "awaiting_answers"),
        (first, "withdrawn"),
    ]
    assert mine[0]["claim_code"][:2] == "C-"
    assert mine[0]["item"]["reference_code"] == item.reference_code

    await sign_in(client, db_session, redis, "someone@example.com")
    assert (await client.get("/claims/mine")).json() == []
