from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, true, update

from core.db.models import Claim, FoundItem, PublicAccount, TransitOperator
from core.lostfound import claims, expiry
from tests import factories
from tests.test_staff_claims import make_claim, make_item


async def status(db_session, claim_id):
    return await db_session.scalar(select(Claim.status).where(Claim.id == claim_id))


async def aged(db_session, claim_id, **days):
    """Moves a claim's clock back: created_at or ready_for_collection_at, by whole days."""
    await db_session.execute(
        update(Claim)
        .where(Claim.id == claim_id)
        .values({column: func.now() - timedelta(days=n) for column, n in days.items()})
    )


async def unanswered(db_session, item, email, days):
    account = await factories.add(db_session, PublicAccount(email=email))
    claim = await claims.start_claim(db_session, item.reference_code, account, collector="Ravi")
    await aged(db_session, claim.id, created_at=days)
    return claim.id


async def test_unanswered_claims_close_after_7_days_even_if_the_item_is_away(
    db_session, counter_staff
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    old = await unanswered(db_session, item, "old@example.com", 8)
    fresh = await unanswered(db_session, item, "fresh@example.com", 6)
    # Answering doesn't need the item, so a missing item doesn't stop the clock.
    item.missing_from_shelf_at = func.now()
    await db_session.flush()

    assert await expiry.expire_claims(db_session) == 1

    assert await status(db_session, old) == "expired_unanswered"
    assert await status(db_session, fresh) == "awaiting_answers"
    collector = await db_session.scalar(
        select(Claim.nominated_collector_name).where(Claim.id == old)
    )
    assert collector is None  # a nominated name goes when the claim closes without a handover


async def test_no_show_claims_close_14_days_after_they_could_collect(db_session, counter_staff):
    counter_id = counter_staff.service_counter_id
    shelf, travelling, lost, judging = [
        await make_item(db_session, counter_id, counter_staff) for _ in range(4)
    ]
    late = await make_claim(db_session, shelf, "late@example.com")
    on_time = await make_claim(db_session, shelf, "ontime@example.com")
    away = await make_claim(db_session, travelling, "away@example.com")
    missing = await make_claim(db_session, lost, "missing@example.com")
    slow = await make_claim(db_session, judging, "slow@example.com", recommendation=None)
    for claim, days in ((late, 15), (on_time, 13), (away, 15), (missing, 15), (slow, 15)):
        await aged(db_session, claim.id, ready_for_collection_at=days, created_at=days)
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    office = await factories.add(db_session, factories.counter(op, "KSG-1"))
    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.id == travelling.id)
        .values(
            status="in_transit",
            destination_service_counter_id=office.id,
            transfer_sent_at=func.now(),
            shelf_location=None,
        )
    )
    await db_session.execute(
        update(FoundItem).where(FoundItem.id == lost.id).values(missing_from_shelf_at=func.now())
    )

    assert await expiry.expire_claims(db_session) == 1

    assert await status(db_session, late.id) == "expired_no_show"
    assert await status(db_session, on_time.id) == "awaiting_staff_decision"
    assert await status(db_session, away.id) == "awaiting_staff_decision"  # couldn't collect
    assert await status(db_session, missing.id) == "awaiting_staff_decision"  # staff lost it
    assert await status(db_session, slow.id) == "judging_answers"  # answered: not unanswered


async def test_expired_claims_count_towards_the_flag(db_session, counter_staff):
    items = [
        await make_item(db_session, counter_staff.service_counter_id, counter_staff)
        for _ in range(3)
    ]
    account = await factories.add(db_session, PublicAccount(email="a@example.com"))
    for item in items:
        claim = await claims.start_claim(db_session, item.reference_code, account)
        await aged(db_session, claim.id, created_at=8)

    assert await expiry.expire_claims(db_session) == 3

    await db_session.refresh(account)
    assert account.is_flagged_for_review is True


async def test_the_claim_page_shows_the_deadlines_the_job_uses(db_session, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    account = await factories.add(db_session, PublicAccount(email="a@example.com"))
    claim = await claims.start_claim(db_session, item.reference_code, account)
    now = datetime.now(UTC)

    view = await claims.claim_for_claimant(db_session, claim.id, account, now)

    assert view is not None
    await db_session.refresh(claim)
    assert view["answer_by"] == claim.created_at + timedelta(days=7)
    assert view["collect_by"] is None

    answered = await make_claim(db_session, item, "b@example.com")
    owner = await db_session.get(PublicAccount, answered.claimant_id)
    await aged(db_session, answered.id, ready_for_collection_at=0)
    await db_session.refresh(answered)
    view = await claims.claim_for_claimant(db_session, answered.id, owner, now)
    assert view is not None
    assert view["answer_by"] is None
    assert answered.ready_for_collection_at is not None
    assert view["collect_by"] == answered.ready_for_collection_at + timedelta(days=14)
    found = await claims.staff_claim(db_session, answered.id, true())
    assert found is not None
    _, _, staff_view = found
    assert staff_view["collect_by"] == view["collect_by"]  # for a walk-in's slip too

    item.missing_from_shelf_at = func.now()
    await db_session.flush()
    await db_session.refresh(item)
    view = await claims.claim_for_claimant(db_session, answered.id, owner, now)
    assert view is not None
    assert view["collect_by"] is None  # no date while staff are locating it
