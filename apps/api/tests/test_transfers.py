from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from app.auth import start_session
from core.db.models import (
    Claim,
    FoundItem,
    FoundItemCustodyEvent,
    PublicAccount,
    ServiceCounter,
    TransitOperator,
)
from core.lostfound import claims
from tests import factories
from tests.test_staff_claims import APPROVE, make_claim, make_item


@pytest.fixture
async def central(db_session, counter_staff):
    """The operator's central office, with its own counter staff, after 24 hours on a shelf."""
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    op.transfer_to_central_after_hours = 24
    office = await factories.add(db_session, factories.counter(op, "KSG-1", is_central_office=True))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", office.id))
    await db_session.commit()
    return staff


async def act_as(client, db_session, redis, staff):
    await db_session.refresh(staff)  # a refused request rolls back and expires loaded rows
    client.cookies["session"] = await start_session(redis, staff, timedelta(hours=1))


async def sent_item(client, db_session, counter_staff, central):
    """A wallet with an answered claim, sent from RCK-1 to the central office."""
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    claim = await make_claim(db_session, item, "a@example.com")
    ref, claim_id = item.reference_code, claim.id
    body = {"destination_service_counter_id": str(central.service_counter_id)}
    assert (await client.post(f"/found-items/{ref}/transfer", json=body)).status_code == 204
    await db_session.commit()
    return ref, claim_id


async def test_sending_moves_the_item_and_its_claims_to_the_destination(
    client, db_session, redis, counter_staff, central
):
    ref, claim_id = await sent_item(client, db_session, counter_staff, central)

    item = await db_session.scalar(select(FoundItem).where(FoundItem.reference_code == ref))
    assert item.status == "in_transit" and item.shelf_location is None
    assert item.destination_service_counter_id == central.service_counter_id
    event = await db_session.scalar(
        select(FoundItemCustodyEvent).where(FoundItemCustodyEvent.event_type == "transfer_sent")
    )
    assert (event.from_service_counter_id, event.to_service_counter_id) == (
        counter_staff.service_counter_id,
        central.service_counter_id,
    )
    assert (await client.get("/claims/queue")).json() == []  # gone from the sender's queue
    assert (await client.get(f"/items/{ref}")).status_code == 200  # still searchable

    await act_as(client, db_session, redis, central)
    assert [c["id"] for c in (await client.get("/claims/queue")).json()] == [str(claim_id)]
    response = await client.post(f"/claims/{claim_id}/decision", json=APPROVE)
    assert response.status_code == 409  # nobody hands it over until it arrives
    assert response.json()["detail"]["code"] == "transition_refused"


@pytest.mark.parametrize("where", ["same counter", "other operator", "missing"])
async def test_sending_is_refused_off_the_rules(client, db_session, counter_staff, central, where):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    destination = central.service_counter_id
    if where == "same counter":
        destination = counter_staff.service_counter_id
    if where == "other operator":
        other = await factories.add(db_session, factories.operator("Indian Railways"))
        destination = (await factories.add(db_session, factories.counter(other, "NDLS-1"))).id
    if where == "missing":
        item.missing_from_shelf_at = func.now()
    ref = item.reference_code
    await db_session.commit()

    body = {"destination_service_counter_id": str(destination)}
    assert (await client.post(f"/found-items/{ref}/transfer", json=body)).status_code == 409


async def test_receiving_puts_it_on_the_destination_shelf(
    client, db_session, redis, queue, counter_staff, central
):
    ref, claim_id = await sent_item(client, db_session, counter_staff, central)
    await db_session.execute(
        update(Claim).where(Claim.id == claim_id).values(ready_for_collection_at=None)
    )
    await db_session.commit()
    assert (await client.post(f"/found-items/{ref}/receive", json={})).status_code == 404  # sender

    await act_as(client, db_session, redis, central)
    await db_session.execute(update(FoundItem).values(matched_at=func.now()))
    await db_session.commit()
    shelf = {"shelf_location": " Rack C, bin 1 "}
    assert (await client.post(f"/found-items/{ref}/receive", json=shelf)).status_code == 204

    item = await db_session.scalar(select(FoundItem).where(FoundItem.reference_code == ref))
    assert item.status == "held" and item.current_service_counter_id == central.service_counter_id
    assert item.destination_service_counter_id is None and item.transfer_sent_at is None
    assert item.shelf_location == "Rack C, bin 1"
    assert item.matched_at is None  # reports filed while it was overdue are still to be checked
    assert queue.jobs == [("index_and_match_found_item", (str(item.id),), {})]
    claim = await db_session.get(Claim, claim_id)
    assert claim.ready_for_collection_at is not None  # the collection clock restarts
    assert (await client.post(f"/found-items/{ref}/receive", json={})).status_code == 404


async def test_an_item_past_its_unclaimed_date_arrives_unclaimed(
    client, db_session, redis, counter_staff, central
):
    ref, _ = await sent_item(client, db_session, counter_staff, central)
    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.reference_code == ref)
        .values(
            handed_in_at=func.now() - timedelta(days=31), created_at=func.now() - timedelta(days=31)
        )
    )
    await db_session.commit()

    await act_as(client, db_session, redis, central)
    await client.post(f"/found-items/{ref}/receive", json={})

    status = await db_session.scalar(
        select(FoundItem.status).where(FoundItem.reference_code == ref)
    )
    assert status == "unclaimed"


async def test_only_the_sender_cancels_and_only_before_it_is_overdue(
    client, db_session, redis, counter_staff, central
):
    ref, _ = await sent_item(client, db_session, counter_staff, central)
    office_id = central.service_counter_id
    await act_as(client, db_session, redis, central)
    assert (await client.post(f"/found-items/{ref}/transfer/cancel", json={})).status_code == 404

    await act_as(client, db_session, redis, counter_staff)
    response = await client.post(
        f"/found-items/{ref}/transfer/cancel", json={"shelf_location": "Rack B"}
    )
    assert response.status_code == 204
    item = await db_session.scalar(select(FoundItem).where(FoundItem.reference_code == ref))
    assert (item.status, item.current_service_counter_id, item.shelf_location) == (
        "held",
        counter_staff.service_counter_id,
        "Rack B",
    )
    types = await db_session.scalars(select(FoundItemCustodyEvent.event_type))
    assert "transfer_cancelled" in list(types)

    body = {"destination_service_counter_id": str(office_id)}
    assert (await client.post(f"/found-items/{ref}/transfer", json=body)).status_code == 204
    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.reference_code == ref)
        .values(transfer_sent_at=func.now() - timedelta(hours=72))
    )
    await db_session.commit()
    assert (await client.post(f"/found-items/{ref}/transfer/cancel", json={})).status_code == 409


async def test_an_overdue_transfer_leaves_search_and_takes_no_new_claims(
    client, db_session, counter_staff, central
):
    ref, _ = await sent_item(client, db_session, counter_staff, central)
    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.reference_code == ref)
        .values(transfer_sent_at=func.now() - timedelta(hours=72, minutes=1))
    )
    await db_session.commit()

    assert (await client.get(f"/items/{ref}")).status_code == 404
    passenger = await factories.add(db_session, PublicAccount(email="b@example.com"))
    await db_session.commit()

    with pytest.raises(claims.ClaimRefused):
        await claims.start_claim(db_session, ref, passenger)


async def test_the_due_list_and_the_home_counts(client, db_session, redis, counter_staff, central):
    rck = await db_session.get(ServiceCounter, counter_staff.service_counter_id)
    old = {
        "handed_in_at": func.now() - timedelta(hours=25),
        "created_at": func.now() - timedelta(hours=25),
    }

    async def item(counter=rck, **kwargs):
        return await factories.add(
            db_session, factories.held_item(counter, counter_staff, **kwargs)
        )

    due = await item(**old)
    await item()  # too new
    await item(missing_from_shelf_at=func.now(), **old)
    office = await db_session.get(ServiceCounter, central.service_counter_id)
    await item(office, **old)  # already at the central office
    waiting = await make_item(db_session, rck.id, counter_staff)
    await db_session.execute(update(FoundItem).where(FoundItem.id == waiting.id).values(**old))
    claim = await make_claim(db_session, waiting, "c@example.com")
    await db_session.execute(
        update(Claim).where(Claim.id == claim.id).values(ready_for_collection_at=func.now())
    )
    due_ref = due.reference_code
    await db_session.commit()

    listing = (await client.get("/transfers")).json()
    assert [(r["reference_code"], r["counter_name"]) for r in listing["due"]] == [
        (due_ref, "KSG-1 counter")
    ]
    assert (await client.get("/staff/home")).json()["transfers_due"] == 1

    body = {"destination_service_counter_id": listing["due"][0]["counter_id"]}
    await client.post(f"/found-items/{due_ref}/transfer", json=body)
    assert [r["reference_code"] for r in (await client.get("/transfers")).json()["sent"]] == [
        due_ref
    ]
    await act_as(client, db_session, redis, central)
    assert (await client.get("/staff/home")).json()["transfers_arriving"] == 1
    listing = (await client.get("/transfers")).json()
    assert listing["due"] == []  # its own old item stays: the central office sends nothing
    arriving = listing["arriving"]
    assert [(r["reference_code"], r["counter_name"], r["overdue"]) for r in arriving] == [
        (due_ref, "RCK-1 counter", False)
    ]
