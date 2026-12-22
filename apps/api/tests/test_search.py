from datetime import datetime, time, timedelta

from sqlalchemy import func, update

from core.db.models import FoundItem
from core.lostfound.hours import IST
from tests import factories

PUBLIC_FIELDS = {
    "reference_code", "summary", "category_slug", "handed_in_at", "counter_name",
    "in_transit", "open_status", "location_note", "map_url", "has_photo",
}  # fmt: skip


async def setup(db_session):
    op = await factories.add(db_session, factories.operator())
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))
    held = await factories.add(
        db_session,
        factories.held_item(
            counter, staff, public_summary="Purple Zorbex umbrella", category_slug="umbrella"
        ),
    )
    draft = await factories.add(
        db_session, factories.draft_item(counter, public_summary="Purple Zorbex umbrella")
    )
    return held, draft, op


async def test_search_finds_public_items_only(client, db_session):
    held, draft, _ = await setup(db_session)

    response = await client.get("/search", params={"q": "zorbex purple"})

    assert response.status_code == 200
    results = response.json()
    assert [r["reference_code"] for r in results] == [held.reference_code]
    assert set(results[0]) == PUBLIC_FIELDS  # nothing beyond the allow-list
    assert results[0]["counter_name"] == "RCK-1 counter"


async def test_every_word_must_match(client, db_session):
    await setup(db_session)
    assert (await client.get("/search", params={"q": "zorbex wallet"})).json() == []


async def test_search_can_keep_to_one_network(client, db_session):
    held, _, op = await setup(db_session)
    other = await factories.add(db_session, factories.operator("Indian Railways"))
    here, there = {"operator_id": f"{op.id}"}, {"operator_id": f"{other.id}"}

    found = (await client.get("/search", params={"q": "zorbex"} | here)).json()
    assert [r["reference_code"] for r in found] == [held.reference_code]
    assert (await client.get("/search", params={"q": "zorbex"} | there)).json() == []


async def test_search_by_day_lost_starts_the_day_before(client, db_session):
    held, _, _ = await setup(db_session)
    day = datetime.now(IST).date() - timedelta(days=5)
    midnight = datetime.combine(day, time(), IST)  # the first moment of that day in India
    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.id == held.id)
        .values(handed_in_at=midnight, created_at=midnight)
    )

    async def count(lost_on) -> int:
        params = {"q": "zorbex", "lost_on": f"{lost_on}"}
        return len((await client.get("/search", params=params)).json())

    assert await count(day - timedelta(days=60)) == 1  # handed in long after the loss
    assert await count(day + timedelta(days=1)) == 1
    assert await count(day + timedelta(days=2)) == 0


async def test_search_refuses_filters_it_cant_read(client):
    for bad in ({"operator_id": "delhi"}, {"lost_on": "yesterday"}, {"lost_on": "0001-01-01"}):
        assert (await client.get("/search", params={"q": "bag"} | bad)).status_code == 422


async def test_item_page_hides_items_that_left_the_shelf(client, db_session):
    held, draft, _ = await setup(db_session)
    held_code, draft_code = held.reference_code, draft.reference_code  # read before any request
    assert (await client.get(f"/items/{held_code}")).status_code == 200

    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.id == held.id)
        .values(status="voided", status_reason="duplicate", duplicate_of_found_item_id=draft.id)
    )
    gone = await client.get(f"/items/{held_code}")
    never = await client.get("/items/LF-2026-99999")
    draft_page = await client.get(f"/items/{draft_code}")
    assert gone.status_code == never.status_code == draft_page.status_code == 404
    assert gone.json() == never.json() == draft_page.json()


async def test_in_transit_item_is_collected_at_its_destination(client, db_session):
    held, _, op = await setup(db_session)
    other = await factories.add(db_session, factories.counter(op, "KSG-1"))
    await db_session.execute(
        update(FoundItem)
        .where(FoundItem.id == held.id)
        .values(
            status="in_transit",
            destination_service_counter_id=other.id,
            transfer_sent_at=func.now(),
        )
    )

    item = (await client.get(f"/items/{held.reference_code}")).json()
    assert (item["counter_name"], item["in_transit"]) == ("KSG-1 counter", True)


async def test_service_counters_lists_every_counter(client, db_session):
    await setup(db_session)
    counters = (await client.get("/service-counters")).json()
    assert [c["short_code"] for c in counters] == ["RCK-1"]
    assert counters[0]["operator_name"] == "Delhi Metro Rail Corporation"
