import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.db.models import (
    Claim,
    FoundItem,
    FoundItemCustodyEvent,
    FoundItemPhoto,
    MatchCandidate,
    PublicAccount,
    ServiceCounter,
    TransitOperator,
)
from core.lostfound import claims, custody
from tests import factories
from tests.test_staff_claims import APPROVE, make_claim, make_item
from tests.test_transfers import act_as


@pytest.fixture
async def supervisor(db_session, counter_staff):
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    boss = await factories.add(db_session, factories.staff(op, "supervisor"))
    await db_session.commit()
    return boss


async def wallet_with_claim(db_session, counter_staff, email="a@example.com"):
    """A wallet with a photo and a claim waiting at the counter."""
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    await factories.add(
        db_session, FoundItemPhoto(found_item_id=item.id, storage_key="k", upload_sha256="s")
    )
    claim = await make_claim(db_session, item, email)
    return item.reference_code, claim.id


async def row(db_session, ref):
    db_session.expire_all()
    return await db_session.scalar(select(FoundItem).where(FoundItem.reference_code == ref))


async def claimant_view(db_session, claim_id):
    claim = await db_session.get(Claim, claim_id)
    passenger = await db_session.get(PublicAccount, claim.claimant_id)
    view = await claims.claim_for_claimant(db_session, claim_id, passenger, datetime.now(UTC))
    assert view is not None
    return view


async def photo_delete_at(db_session, ref):
    return await db_session.scalar(
        select(FoundItemPhoto.delete_at)
        .join(FoundItem, FoundItem.id == FoundItemPhoto.found_item_id)
        .where(FoundItem.reference_code == ref)
    )


async def test_a_missing_item_leaves_search_and_cant_be_handed_over(
    client, db_session, counter_staff
):
    ref, claim_id = await wallet_with_claim(db_session, counter_staff)

    assert (await client.post(f"/found-items/{ref}/mark-missing")).status_code == 204
    assert (await client.post(f"/found-items/{ref}/mark-missing")).status_code == 409

    assert (await client.get(f"/items/{ref}")).status_code == 404
    assert (await client.post(f"/claims/{claim_id}/decision", json=APPROVE)).status_code == 409
    assert (await claimant_view(db_session, claim_id))["staff_locating"] is True
    assert (await client.get("/found-items")).json()[0]["missing"] is True
    newcomer = await factories.add(db_session, PublicAccount(email="b@example.com"))
    with pytest.raises(claims.ClaimRefused):
        await claims.start_claim(db_session, ref, newcomer)


async def test_found_again_restarts_the_collection_clock(client, db_session, queue, counter_staff):
    ref, claim_id = await wallet_with_claim(db_session, counter_staff)
    await client.post(f"/found-items/{ref}/mark-missing")
    await db_session.execute(
        update(Claim).where(Claim.id == claim_id).values(ready_for_collection_at=None)
    )
    await db_session.execute(
        update(FoundItem).values(matched_at=func.now(), match_failed_attempts=3)
    )
    await db_session.commit()

    assert (await client.post(f"/found-items/{ref}/mark-found")).status_code == 204

    item = await row(db_session, ref)
    assert item.missing_from_shelf_at is None
    # reports filed while it was missing are still to be checked
    assert item.matched_at is None and item.match_failed_attempts == 0
    assert queue.jobs == [("index_and_match_found_item", (str(item.id),), {})]
    assert (await db_session.get(Claim, claim_id)).ready_for_collection_at is not None
    assert (await client.get(f"/items/{ref}")).status_code == 200
    events = list(await db_session.scalars(select(FoundItemCustodyEvent.event_type)))
    assert {"marked_missing", "marked_found"} <= set(events)
    assert (await client.post(f"/found-items/{ref}/mark-found")).status_code == 409


async def test_handing_over_schedules_the_photos_for_deletion(client, db_session, counter_staff):
    ref, claim_id = await wallet_with_claim(db_session, counter_staff)

    assert (await client.post(f"/claims/{claim_id}/decision", json=APPROVE)).status_code == 204

    assert await photo_delete_at(db_session, ref) is not None


async def test_a_supervisor_disposes_and_claimants_see_why(
    client, db_session, redis, counter_staff, supervisor
):
    ref, claim_id = await wallet_with_claim(db_session, counter_staff)
    found_id = await db_session.scalar(select(FoundItem.id).where(FoundItem.reference_code == ref))
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    for status in ("released_to_reporter", "dismissed_by_staff"):
        report = await factories.add(
            db_session, factories.open_report(op, filed_by_staff_id=counter_staff.id)
        )
        pair = MatchCandidate(found_item_id=found_id, lost_report_id=report.id, status=status)
        await factories.add(db_session, pair)
    await db_session.commit()
    body = {"reason": "Unclaimed for 3 months", "method": "auction"}
    assert (await client.post(f"/found-items/{ref}/dispose", json=body)).status_code == 403

    await act_as(client, db_session, redis, supervisor)
    await client.post(f"/found-items/{ref}/mark-missing")
    assert (await client.post(f"/found-items/{ref}/dispose", json=body)).status_code == 204

    item = await row(db_session, ref)
    assert (item.status, item.disposal_method, item.missing_from_shelf_at) == (
        "disposed",
        "auction",
        None,
    )
    assert await photo_delete_at(db_session, ref) is not None
    view = await claimant_view(db_session, claim_id)
    assert view["status"] == "closed_item_unavailable"
    pairs = await db_session.scalars(select(MatchCandidate.status))
    assert sorted(pairs) == ["closed_item_unavailable", "dismissed_by_staff"]
    assert view["closed_reason"].startswith("This item was passed on under the operator's process")
    assert "3 months" not in str(view)  # staff's reason stays with staff
    assert view["help_contact"] == "155370"


async def test_an_overdue_transfer_is_disposed_as_never_arrived(
    client, db_session, redis, counter_staff, supervisor
):
    ref, _ = await wallet_with_claim(db_session, counter_staff)
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    office = await factories.add(db_session, factories.counter(op, "KSG-1"))
    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.reference_code == ref)
        .values(
            status="in_transit",
            destination_service_counter_id=office.id,
            transfer_sent_at=func.now(),
        )
    )
    await db_session.commit()
    await act_as(client, db_session, redis, supervisor)
    never = {"reason": "Never arrived", "method": "other"}

    assert (await client.post(f"/found-items/{ref}/dispose", json=never)).status_code == 409
    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.reference_code == ref)
        .values(transfer_sent_at=func.now() - timedelta(hours=72))
    )
    await db_session.commit()
    sold = {"reason": "Never arrived", "method": "auction"}
    assert (await client.post(f"/found-items/{ref}/dispose", json=sold)).status_code == 409
    assert (await client.post(f"/found-items/{ref}/dispose", json=never)).status_code == 204

    item = await row(db_session, ref)
    assert (item.status, item.destination_service_counter_id) == ("disposed", None)


async def test_a_supervisor_voids_a_duplicate_and_claimants_are_pointed_on(
    client, db_session, redis, counter_staff, supervisor
):
    ref, claim_id = await wallet_with_claim(db_session, counter_staff)
    keep = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    other_op = await factories.add(db_session, factories.operator("Indian Railways"))
    elsewhere = await factories.add(db_session, factories.counter(other_op, "NDLS-1"))
    stranger = await factories.add(db_session, factories.held_item(elsewhere, counter_staff))
    keep_ref, stranger_ref = keep.reference_code, stranger.reference_code
    await db_session.commit()
    await act_as(client, db_session, redis, supervisor)

    async def void(duplicate_of):
        body = {"reason": "Logged twice", "duplicate_of": duplicate_of}
        return (await client.post(f"/found-items/{ref}/void", json=body)).status_code

    assert await void(None) == 422
    assert await void("LF-NOPE") == 422
    assert await void(ref) == 409  # itself
    assert await void(stranger_ref) == 409  # another operator
    assert await void(keep_ref.lower()) == 204

    item = await row(db_session, ref)
    assert item.status == "voided" and item.duplicate_of_found_item_id is not None
    view = await claimant_view(db_session, claim_id)
    assert view["status"] == "closed_item_unavailable"
    assert view["same_item_reference_code"] == keep_ref


async def test_the_item_page_shows_open_claims_with_masked_emails(
    client, db_session, redis, counter_staff
):
    ref, claim_id = await wallet_with_claim(db_session, counter_staff, "asha.verma@example.com")

    page = (await client.get(f"/found-items/{ref.lower()}")).json()

    assert page["status"] == "held" and page["counter_name"] == "RCK-1 counter"
    assert page["claims"] == [
        {
            "id": str(claim_id),
            "claim_code": page["claims"][0]["claim_code"],
            "status": "awaiting_staff_decision",
            "claimant": "a***@example.com",
            "system_recommendation": "likely_owner",
        }
    ]
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    other = await factories.add(db_session, factories.counter(op, "HKS-1"))
    other_staff = await factories.add(db_session, factories.staff(op, "counter_staff", other.id))
    await db_session.commit()
    await act_as(client, db_session, redis, other_staff)
    assert (await client.get(f"/found-items/{ref}")).status_code == 404


async def test_a_claimant_sees_a_delayed_transfer(db_session, counter_staff):
    ref, claim_id = await wallet_with_claim(db_session, counter_staff)
    rck = await db_session.get(ServiceCounter, counter_staff.service_counter_id)
    op = await db_session.get(TransitOperator, rck.transit_operator_id)
    office = await factories.add(db_session, factories.counter(op, "KSG-1"))
    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.reference_code == ref)
        .values(
            status="in_transit",
            destination_service_counter_id=office.id,
            transfer_sent_at=func.now() - timedelta(hours=71),
        )
    )
    assert (await claimant_view(db_session, claim_id))["delayed"] is False
    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.reference_code == ref)
        .values(transfer_sent_at=func.now() - timedelta(hours=72))
    )
    db_session.expire_all()
    assert (await claimant_view(db_session, claim_id))["delayed"] is True


async def test_voiding_a_pair_into_each_other_waits_for_the_first(db_engine):
    """Two supervisors at the same moment: A as a duplicate of B, and B of A. The second waits for
    the first lock, then finds its record already gone. Needs committed rows and two connections,
    so it cleans up after itself."""
    async with AsyncSession(db_engine, expire_on_commit=False) as setup:
        op = await factories.add(setup, factories.operator())
        counter = await factories.add(setup, factories.counter(op, "RCK-1"))
        boss = await factories.add(setup, factories.staff(op, "supervisor"))
        a = await factories.add(setup, factories.held_item(counter, boss))
        b = await factories.add(setup, factories.held_item(counter, boss))
        await setup.commit()
    try:
        async with (
            AsyncSession(db_engine) as first,
            AsyncSession(db_engine) as second,
        ):
            item, keep = await custody.lock_pair(first, a.reference_code, b.reference_code, true())
            assert item and keep
            other = asyncio.ensure_future(
                custody.lock_pair(second, b.reference_code, a.reference_code, true())
            )
            await asyncio.sleep(0.3)
            assert not other.done()  # waiting for the first supervisor's locks

            await custody.void_duplicate(first, item, boss, "Logged twice", keep)
            await first.commit()
            item_b, keep_a = await asyncio.wait_for(other, 5)
            assert item_b and keep_a
            assert keep_a.status == "voided"
            with pytest.raises(custody.TransitionRefused):
                await custody.void_duplicate(second, item_b, boss, "Logged twice", keep_a)
    finally:
        async with db_engine.begin() as conn:
            await conn.execute(text("TRUNCATE transit_operators CASCADE"))
