from datetime import timedelta

from sqlalchemy import func, select, true, update

from core.db.models import Claim, FoundItem, FoundItemVerificationQuestion, PublicAccount
from core.lostfound import claims
from tests import factories
from tests.test_claim_flow import sign_in
from tests.test_item_lifecycle import supervisor  # noqa: F401  (fixture)
from tests.test_staff_claims import REJECT, make_claim, make_item
from tests.test_transfers import act_as


async def paused_at(db_session, item_id):
    return await db_session.scalar(
        select(FoundItem.claims_paused_at).where(FoundItem.id == item_id)
    )


async def fail(db_session, item, account):
    """An online claim the account withdraws: it closes as a failed attempt."""
    claim = await claims.start_claim(db_session, item.reference_code, account)
    await claims.withdraw_claim(db_session, claim.id, account)


async def test_two_failed_claims_use_up_an_accounts_attempts_on_an_item(
    client, db_session, redis, counter_staff
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    ref = item.reference_code
    account = await sign_in(client, db_session, redis, "a@example.com")
    await fail(db_session, item, account)
    # A claim closed because the item left isn't the claimant's failure, so it doesn't count.
    gone = await claims.start_claim(db_session, ref, account)
    await db_session.execute(
        update(Claim)
        .where(Claim.id == gone.id)
        .values(status="closed_item_unavailable", closed_at=func.now())
    )
    await db_session.commit()

    second = await client.post("/claims", json={"reference_code": ref})
    assert second.status_code == 201
    assert (await client.post(f"/claims/{second.json()['id']}/withdraw")).status_code == 204

    response = await client.post("/claims", json={"reference_code": ref})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "attempt_limit_reached"


async def test_the_fifth_answered_online_claim_pauses_the_item(
    client,
    db_session,
    redis,
    counter_staff,
    supervisor,  # noqa: F811
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    ref, item_id = item.reference_code, item.id
    for n in range(4):
        await make_claim(db_session, item, f"p{n}@example.com", recommendation=None)
    walk_in = await claims.start_assisted_claim(db_session, ref, counter_staff, true())
    [question] = await db_session.scalars(
        select(FoundItemVerificationQuestion.id).where(
            FoundItemVerificationQuestion.found_item_id == item_id
        )
    )
    await claims.submit_assisted_answers(db_session, walk_in.id, true(), {question: "Priya"})
    unanswered = await factories.add(db_session, PublicAccount(email="later@example.com"))
    await claims.start_claim(db_session, ref, unanswered)
    assert await paused_at(db_session, item_id) is None  # walk-ins and unanswered don't count

    await make_claim(db_session, item, "p4@example.com", recommendation=None)
    assert await paused_at(db_session, item_id) is not None
    await db_session.commit()

    assert (await client.post(f"/found-items/{ref}/resume-claims")).status_code == 403
    await act_as(client, db_session, redis, supervisor)
    assert (await client.post(f"/found-items/{ref}/resume-claims")).status_code == 204
    assert (await client.post(f"/found-items/{ref}/resume-claims")).status_code == 409

    item = await db_session.get(FoundItem, item_id)
    await db_session.refresh(item)
    assert item.claims_paused_at is None and item.claims_resumed_at is not None
    # Answers from before the resume don't count again: one more answer doesn't pause it.
    await make_claim(db_session, item, "p5@example.com", recommendation=None)
    assert await paused_at(db_session, item_id) is None


async def test_claims_with_no_questions_count_towards_a_pause(db_session, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    await db_session.execute(
        update(FoundItemVerificationQuestion)
        .where(FoundItemVerificationQuestion.found_item_id == item.id)
        .values(withdrawn_at=func.now())
    )
    for n in range(5):
        account = await factories.add(db_session, PublicAccount(email=f"p{n}@example.com"))
        await claims.start_claim(db_session, item.reference_code, account)

    assert await paused_at(db_session, item.id) is not None


async def flagged(db_session, account_id):
    return await db_session.scalar(
        select(PublicAccount.is_flagged_for_review).where(PublicAccount.id == account_id)
    )


async def test_failed_claims_on_three_different_items_flag_the_account(db_session, counter_staff):
    items = [
        await make_item(db_session, counter_staff.service_counter_id, counter_staff)
        for _ in range(3)
    ]
    account = await factories.add(db_session, PublicAccount(email="a@example.com"))
    await fail(db_session, items[0], account)
    await fail(db_session, items[0], account)
    await fail(db_session, items[1], account)
    assert await flagged(db_session, account.id) is False  # three failures, two items

    await fail(db_session, items[2], account)
    assert await flagged(db_session, account.id) is True


async def test_a_rejected_walk_in_claim_counts_for_the_recorded_account(db_session, counter_staff):
    items = [
        await make_item(db_session, counter_staff.service_counter_id, counter_staff)
        for _ in range(3)
    ]
    account = await factories.add(db_session, PublicAccount(email="a@example.com"))
    await fail(db_session, items[0], account)
    await fail(db_session, items[1], account)
    walk_in = await claims.start_assisted_claim(
        db_session, items[2].reference_code, counter_staff, true()
    )
    await claims.record_walk_in(db_session, walk_in.id, true(), account.id)
    await db_session.execute(
        update(Claim).where(Claim.id == walk_in.id).values(status="awaiting_staff_decision")
    )

    await claims.reject_claim(
        db_session,
        walk_in.id,
        true(),
        counter_staff,
        REJECT["rejection_reason_code"],
        REJECT["decision_reason"],
    )

    assert await flagged(db_session, account.id) is True
    found = await claims.staff_claim(db_session, walk_in.id, true())
    assert found is not None
    _, _, view = found
    assert view["claimant_flagged"] is True  # staff see the flag on the walk-in claim too


async def test_only_recent_failures_after_the_last_clear_count(db_session, counter_staff):
    items = [
        await make_item(db_session, counter_staff.service_counter_id, counter_staff)
        for _ in range(4)
    ]
    account = await factories.add(db_session, PublicAccount(email="a@example.com"))
    await fail(db_session, items[0], account)
    await fail(db_session, items[1], account)
    await db_session.execute(
        update(Claim)
        .where(Claim.found_item_id == items[0].id)
        .values(closed_at=func.now() - timedelta(days=8))
    )
    await fail(db_session, items[2], account)
    assert await flagged(db_session, account.id) is False  # the first is over 7 days old

    # A supervisor clears the flag; failures closed before that stop counting.
    await db_session.execute(
        update(Claim)
        .where(Claim.claimant_id == account.id)
        .values(closed_at=Claim.closed_at - timedelta(hours=1))
    )
    await db_session.execute(
        update(PublicAccount)
        .where(PublicAccount.id == account.id)
        .values(flag_cleared_at=func.now() - timedelta(minutes=30))
    )
    await fail(db_session, items[3], account)
    assert await flagged(db_session, account.id) is False  # a clear wipes the slate
