"""The daily job that flags items nobody has come for (section 6.6)."""

from datetime import timedelta

from sqlalchemy import func, select, update

from core.db.models import FoundItem, FoundItemCustodyEvent, TransitOperator
from core.lostfound import custody
from tests import factories
from tests.test_staff_claims import APPROVE, make_claim, make_item


async def item_aged(db_session, staff, days, **values):
    """An item handed in `days` ago at the staff member's counter."""
    item = await make_item(db_session, staff.service_counter_id, staff)
    at = func.now() - timedelta(days=days)
    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.id == item.id)
        .values(handed_in_at=at, created_at=at, **values)
    )
    return item


async def statuses(db_session):
    rows = await db_session.execute(select(FoundItem.id, FoundItem.status))
    return {item_id: status for item_id, status in rows}


async def test_items_past_their_operators_date_are_marked_once(db_session, counter_staff):
    op = await db_session.get_one(TransitOperator, counter_staff.transit_operator_id)
    office = await factories.add(db_session, factories.counter(op, "KSG-1"))
    patient = factories.operator("Indian Railways")
    patient.unclaimed_after_days = 60
    await factories.add(db_session, patient)
    counter = await factories.add(db_session, factories.counter(patient, "NDLS-1"))
    other = await factories.add(db_session, factories.staff(patient, "counter_staff", counter.id))
    due = await item_aged(db_session, counter_staff, 30)
    recent = await item_aged(db_session, counter_staff, 29)
    not_yet_there = await item_aged(db_session, other, 59)
    due_there = await item_aged(db_session, other, 60)
    travelling = await item_aged(
        db_session,
        counter_staff,
        90,
        status="in_transit",
        destination_service_counter_id=office.id,
        transfer_sent_at=func.now(),
    )

    assert await custody.mark_unclaimed_items(db_session) == 2
    assert await custody.mark_unclaimed_items(db_session) == 0

    assert await statuses(db_session) == {
        due.id: "unclaimed",
        recent.id: "held",
        not_yet_there.id: "held",
        due_there.id: "unclaimed",
        travelling.id: "in_transit",
    }
    events = await db_session.scalars(
        select(FoundItemCustodyEvent).where(FoundItemCustodyEvent.event_type == "marked_unclaimed")
    )
    assert {(e.found_item_id, e.from_service_counter_id) for e in events} == {
        (due.id, counter_staff.service_counter_id),
        (due_there.id, counter.id),
    }


async def test_an_owner_can_still_find_and_collect_an_unclaimed_item(
    client, db_session, counter_staff
):
    item = await item_aged(db_session, counter_staff, 31)
    item_id, ref = item.id, item.reference_code
    claim = await make_claim(db_session, item, "late@example.com")
    claim_id = claim.id

    await custody.mark_unclaimed_items(db_session)
    await db_session.commit()

    assert (await client.get(f"/items/{ref}")).status_code == 200
    assert (await client.get("/found-items")).json()[0]["status"] == "unclaimed"
    approved = await client.post(f"/claims/{claim_id}/decision", json=APPROVE)
    assert approved.status_code == 204
    assert (await statuses(db_session))[item_id] == "returned_to_owner"
