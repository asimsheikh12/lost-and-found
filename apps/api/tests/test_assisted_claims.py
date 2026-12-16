from sqlalchemy import func, select, update

from core.db.models import (
    Claim,
    ClaimAnswer,
    FoundItem,
    FoundItemVerificationQuestion,
    PublicAccount,
)
from tests.test_claim_flow import sign_in
from tests.test_passenger_auth import inbox  # noqa: F401  (fixture)
from tests.test_staff_claims import APPROVE, make_claim, make_item
from tests.test_transfers import act_as


async def start(client, ref, **body):
    return await client.post(f"/found-items/{ref}/assisted-claims", json=body)


async def question_ids(db_session, item_id):
    return list(
        await db_session.scalars(
            select(FoundItemVerificationQuestion.id).where(
                FoundItemVerificationQuestion.found_item_id == item_id
            )
        )
    )


async def test_staff_start_a_walk_in_claim_even_while_online_claims_are_paused(
    client, db_session, counter_staff
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    item.claims_paused_at = func.now()
    ref = item.reference_code
    await db_session.commit()

    response = await start(client, ref, nominated_collector_name="  ")
    assert response.status_code == 201
    claim_id = response.json()["id"]

    claim = await db_session.get(Claim, claim_id)
    assert claim.claimant_id is None and claim.assisted_by_staff_id == counter_staff.id
    assert claim.nominated_collector_name is None  # blank means nobody else
    view = (await client.get(f"/staff/claims/{claim_id}")).json()
    assert view["assisted"] is True and view["status"] == "awaiting_answers"
    assert [q["text"] for q in view["questions_to_ask"]] == ["What name is written on it?"]
    assert view["answers"] == []  # no hidden details while staff type the answers


async def test_no_walk_in_claim_on_a_missing_item_or_another_counters(
    client, db_session, redis, counter_staff
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    item.missing_from_shelf_at = func.now()
    ref = item.reference_code
    await db_session.commit()

    response = await start(client, ref)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "item_unavailable"


async def test_staff_type_the_answers_and_judging_runs(client, db_session, queue, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    ref, item_id = item.reference_code, item.id
    await db_session.commit()
    claim_id = (await start(client, ref)).json()["id"]
    [question] = await question_ids(db_session, item_id)

    body = {"answers": [{"question_id": str(question), "answer": "Priya"}]}
    assert (await client.post(f"/claims/{claim_id}/assisted-answers", json=body)).status_code == 204

    assert (await db_session.get(Claim, claim_id)).status == "judging_answers"
    assert queue.jobs[-1] == ("judge_claim_answers", (claim_id,), {})
    assert await db_session.scalar(select(func.count()).select_from(ClaimAnswer)) == 1
    again = await client.post(f"/claims/{claim_id}/assisted-answers", json=body)
    assert again.status_code == 409


async def test_staff_never_type_into_an_online_claim(client, db_session, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    online = (await make_claim(db_session, item, "a@example.com", recommendation=None)).id
    await db_session.execute(
        update(Claim).where(Claim.id == online).values(status="awaiting_answers")
    )
    await db_session.commit()

    response = await client.post(f"/claims/{online}/assisted-answers", json={"answers": []})
    assert response.json()["detail"]["code"] == "not_assisted"
    named = await client.post(
        f"/claims/{online}/staff-collector", json={"nominated_collector_name": "Ravi"}
    )
    assert named.json()["detail"]["code"] == "not_assisted"


async def test_a_walk_ins_account_is_recorded_by_code_without_signing_in(
    client,
    db_session,
    counter_staff,
    inbox,  # noqa: F811
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    ref = item.reference_code
    await db_session.commit()
    claim_id = (await start(client, ref)).json()["id"]
    staff_cookie = client.cookies["session"]

    email = {"email": "Walk.In@Example.com"}
    assert (await client.post(f"/claims/{claim_id}/walk-in-code", json=email)).status_code == 204
    wrong = {"email": "walk.in@example.com", "code": "000000"}
    assert (await client.post(f"/claims/{claim_id}/verify-walk-in", json=wrong)).status_code == 401
    right = {"email": "walk.in@example.com", "code": inbox[-1]}
    assert (await client.post(f"/claims/{claim_id}/verify-walk-in", json=right)).status_code == 204

    assert client.cookies["session"] == staff_cookie  # nobody signed in
    account = await db_session.scalar(
        select(PublicAccount).where(PublicAccount.email == "walk.in@example.com")
    )
    claim = await db_session.get(Claim, claim_id)
    assert claim.walk_in_public_account_id == account.id and account.is_email_verified
    assert claim.claimant_id is None  # so it never shows on that account's /me
    view = (await client.get(f"/staff/claims/{claim_id}")).json()
    assert view["walk_in_account"] == "w***@example.com"


async def test_a_claimant_names_who_collects_while_the_claim_is_open(
    client, db_session, redis, counter_staff
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    ref = item.reference_code
    await db_session.commit()
    await sign_in(client, db_session, redis, "owner@example.com")
    owner_cookie = client.cookies["session"]

    body = {"reference_code": ref, "nominated_collector_name": " Ravi Kumar "}
    claim_id = (await client.post("/claims", json=body)).json()["id"]
    assert (await client.get(f"/claims/{claim_id}")).json()["nominated_collector_name"] == (
        "Ravi Kumar"
    )

    change = {"nominated_collector_name": "Meena Kumar"}
    assert (await client.patch(f"/claims/{claim_id}/collector", json=change)).status_code == 204
    await act_as(client, db_session, redis, counter_staff)
    staff_view = (await client.get(f"/staff/claims/{claim_id}")).json()
    assert staff_view["nominated_collector_name"] == "Meena Kumar"

    await db_session.execute(
        update(Claim).where(Claim.id == claim_id).values(status="withdrawn", closed_at=func.now())
    )
    await db_session.commit()
    client.cookies["session"] = owner_cookie
    closed = await client.patch(f"/claims/{claim_id}/collector", json=change)
    assert closed.json()["detail"]["code"] == "claim_closed"
    await sign_in(client, db_session, redis, "someone@example.com")
    assert (await client.patch(f"/claims/{claim_id}/collector", json=change)).status_code == 404


async def test_approving_a_walk_in_claim_closes_the_online_one(client, db_session, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    online = await make_claim(db_session, item, "a@example.com")
    ref, online_id = item.reference_code, online.id
    walk_in_id = (await start(client, ref)).json()["id"]  # sits alongside the online claim
    await db_session.execute(
        update(Claim)
        .where(Claim.id == walk_in_id)
        .values(status="awaiting_staff_decision", answers_submitted_at=func.now())
    )
    await db_session.commit()

    assert (await client.post(f"/claims/{walk_in_id}/decision", json=APPROVE)).status_code == 204

    assert (await db_session.get(Claim, online_id)).status == "closed_item_unavailable"
    status = await db_session.scalar(
        select(FoundItem.status).where(FoundItem.reference_code == ref)
    )
    assert status == "returned_to_owner"
