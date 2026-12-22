from sqlalchemy import select, update

from core.crypto import encrypt
from core.db.models import (
    AccessEvent,
    Claim,
    ClaimAnswer,
    FoundItem,
    FoundItemCustodyEvent,
    FoundItemHiddenDetail,
    FoundItemVerificationQuestion,
    PublicAccount,
    ServiceCounter,
    TransitOperator,
)
from core.lostfound import claims, custody
from core.lostfound.codes import show_code
from tests import factories

APPROVE = {
    "decision": "approve",
    "decision_reason": "Unlocked the phone in front of me",
    "collector_name": "Asha Verma",
    "collector_id_type": "aadhaar",
    "collector_id_last4": "4821",
    "proof_items_checked": ["photo_id_matches_card_inside"],
}
REJECT = {
    "decision": "reject",
    "rejection_reason_code": "proof_did_not_match",
    "decision_reason": "Card name was different",
}


async def make_item(db_session, counter_id, reviewer):
    counter = await db_session.get(ServiceCounter, counter_id)
    item = await factories.add(
        db_session,
        factories.held_item(
            counter, reviewer, category_slug="wallet", current_question_set_version=None
        ),
    )
    detail = await factories.add(
        db_session,
        FoundItemHiddenDetail(
            found_item_id=item.id,
            detail_kind="written_name",
            value_encrypted=encrypt("Priya Sharma"),
        ),
    )
    await custody.publish_question_set(
        db_session, item.id, 1, [(detail.id, "What name is written on it?", "generated")]
    )
    return item


async def make_claim(
    db_session, item, email, answer="Priya", recommendation: str | None = "likely_owner"
):
    """A claim judged and waiting for staff, unless recommendation is None (still judging)."""
    passenger = await factories.add(db_session, PublicAccount(email=email))
    claim = await claims.start_claim(db_session, item.reference_code, passenger)
    question = await db_session.scalar(
        select(FoundItemVerificationQuestion.id).where(
            FoundItemVerificationQuestion.found_item_id == item.id
        )
    )
    await claims.submit_answers(db_session, claim.id, passenger, {question: answer})
    if recommendation:
        await db_session.execute(
            update(Claim)
            .where(Claim.id == claim.id)
            .values(status="awaiting_staff_decision", system_recommendation=recommendation)
        )
        await db_session.execute(
            update(ClaimAnswer)
            .where(ClaimAnswer.claim_id == claim.id)
            .values(
                answer_verdict="partly_correct",
                verdict_reason_encrypted=encrypt("First name only."),
            )
        )
    await db_session.commit()  # so a refused request's rollback keeps them
    return claim


async def test_lookup_ignores_case_and_dashes_and_stays_in_the_operator(
    client, db_session, counter_staff
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    claim = await make_claim(db_session, item, "a@example.com")
    typed = show_code(claim.claim_code).lower() + " "

    assert (await client.get("/claims/lookup", params={"code": typed})).json() == {
        "claim_id": str(claim.id),
        "counter_name": None,
    }

    # Another counter of the same operator: only its name.
    other = await factories.add(
        db_session,
        factories.counter(
            await db_session.get(TransitOperator, counter_staff.transit_operator_id), "KG-1"
        ),
    )
    await db_session.execute(
        update(FoundItem).where(FoundItem.id == item.id).values(current_service_counter_id=other.id)
    )
    assert (await client.get("/claims/lookup", params={"code": typed})).json() == {
        "claim_id": None,
        "counter_name": "KG-1 counter",
    }

    # Another operator: nothing at all.
    elsewhere = await factories.add(db_session, factories.operator("Indian Railways"))
    await db_session.execute(
        update(ServiceCounter)
        .where(ServiceCounter.id == other.id)
        .values(transit_operator_id=elsewhere.id)
    )
    assert (await client.get("/claims/lookup", params={"code": typed})).status_code == 404


async def test_queue_puts_likely_owners_first_and_unlikely_last(client, db_session, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    unlikely = await make_claim(db_session, item, "u@example.com", recommendation="unlikely_owner")
    judging = await make_claim(db_session, item, "j@example.com", recommendation=None)
    likely = await make_claim(db_session, item, "l@example.com")

    queue = (await client.get("/claims/queue")).json()

    assert [c["id"] for c in queue] == [str(likely.id), str(unlikely.id), str(judging.id)]
    assert (await client.get("/staff/home")).json()["claims_to_decide"] == 3


async def test_hidden_details_show_once_answered_and_are_logged_once(
    client, db_session, counter_staff
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    passenger = await factories.add(db_session, PublicAccount(email="w@example.com"))
    unanswered = await claims.start_claim(db_session, item.reference_code, passenger)
    answered = await make_claim(db_session, item, "a@example.com")

    before = (await client.get(f"/staff/claims/{unanswered.id}")).json()
    after = (await client.get(f"/staff/claims/{answered.id}")).json()
    await client.get(f"/staff/claims/{answered.id}")  # the page refreshing itself

    assert before["answers"] == []
    assert after["answers"] == [
        {
            "question": "What name is written on it?",
            "hidden_detail": "Priya Sharma",
            "answer": "Priya",
            "not_sure": False,
            "verdict": "partly_correct",
            "reason": "First name only.",
            "withdrawn": False,
        }
    ]
    events = (await db_session.execute(select(AccessEvent.action, AccessEvent.claim_id))).all()
    assert events == [("viewed_hidden_details", answered.id)]


async def test_decide_without_waiting_only_while_judging(client, db_session, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    claim = await make_claim(db_session, item, "a@example.com", recommendation=None)
    url = f"/claims/{claim.id}/decide-without-recommendation"

    assert (await client.post(url)).status_code == 204
    assert (await client.post(url)).json()["detail"]["code"] == "not_judging"
    await db_session.refresh(claim)
    assert (claim.status, claim.system_recommendation) == (
        "awaiting_staff_decision",
        "manual_check",
    )


async def test_more_proof_keeps_the_claim_open(client, db_session, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    claim = await make_claim(db_session, item, "a@example.com")
    url = f"/claims/{claim.id}/request-proof"

    assert (await client.post(url, json={"proof_requested": ["made_up"]})).status_code == 422
    body = {"proof_requested": ["proof_for_valuables_inside"]}
    assert (await client.post(url, json=body)).status_code == 204

    await db_session.refresh(claim)
    assert claim.status == "awaiting_staff_decision"
    assert claim.proof_requested == ["proof_for_valuables_inside"]


async def test_approval_is_the_handover(client, db_session, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    other = await make_claim(db_session, item, "other@example.com", recommendation=None)
    claim = await make_claim(db_session, item, "a@example.com")
    # read before any request: a refused request rolls back and expires loaded rows
    other_id, code = other.id, item.reference_code

    assert (await client.post(f"/claims/{claim.id}/decision", json=APPROVE)).status_code == 204

    await db_session.refresh(item)
    await db_session.refresh(claim)
    await db_session.refresh(other)
    assert item.status == "returned_to_owner"
    assert (claim.status, claim.collector_id_last4, claim.decided_by_staff_id) == (
        "approved",
        "4821",
        counter_staff.id,
    )
    assert claim.closed_at is not None
    assert (other.status, other.closed_at is not None) == ("closed_item_unavailable", True)
    event = await db_session.scalar(
        select(FoundItemCustodyEvent.event_type).where(
            FoundItemCustodyEvent.found_item_id == item.id
        )
    )
    assert event == "returned_to_owner"
    assert (await client.get(f"/items/{code}")).status_code == 404  # left search
    again = await client.post(f"/claims/{other_id}/decision", json=APPROVE)
    assert again.status_code == 409


async def test_a_rejection_tells_the_claimant_nothing_about_the_answers(
    client, db_session, redis, counter_staff
):
    from app.auth import start_session

    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    claim = await make_claim(db_session, item, "a@example.com")

    assert (await client.post(f"/claims/{claim.id}/decision", json=REJECT)).status_code == 204

    passenger = await db_session.get(PublicAccount, claim.claimant_id)
    from datetime import timedelta

    client.cookies["session"] = await start_session(redis, passenger, timedelta(hours=1))
    response = await client.get(f"/claims/{claim.id}")
    seen = response.json()
    assert seen["status"] == "rejected"
    assert seen["rejection_reason"] == "The proof you showed didn't match the item."
    assert seen["help_contact"] == "155370"
    for word in ("partly_correct", "First name only", "Card name was different", "likely_owner"):
        assert word not in response.text


async def test_staff_only_see_claims_on_their_counters(client, db_session, counter_staff):
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    other = await factories.add(db_session, factories.counter(op, "KG-1"))
    item = await make_item(db_session, other.id, counter_staff)
    claim_id = (await make_claim(db_session, item, "a@example.com")).id

    assert (await client.get(f"/staff/claims/{claim_id}")).status_code == 404
    assert (await client.post(f"/claims/{claim_id}/decision", json=APPROVE)).status_code == 404
    assert (await client.get("/claims/queue")).json() == []


async def test_passengers_cant_use_staff_routes(client, db_session):
    assert (await client.get("/claims/queue")).status_code == 401
    assert (await client.get("/claims/lookup", params={"code": "C-AAA-AAA"})).status_code == 401


async def test_staff_hear_that_the_check_is_failing_and_who_collected(
    client, db_session, counter_staff
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    claim = await make_claim(db_session, item, "a@example.com", recommendation=None)
    await db_session.commit()
    url = f"/staff/claims/{claim.id}"
    assert (await client.get(url)).json()["check_failing"] is False

    claim.judging_failed_attempts = 1
    await db_session.commit()
    assert (await client.get(url)).json()["check_failing"] is True

    await client.post(f"/claims/{claim.id}/decide-without-recommendation")
    assert (await client.post(f"/claims/{claim.id}/decision", json=APPROVE)).status_code == 204
    done = (await client.get(url)).json()
    assert done["check_failing"] is False
    assert done["collector_name"] == APPROVE["collector_name"]
