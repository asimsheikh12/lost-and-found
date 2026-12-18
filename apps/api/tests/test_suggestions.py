import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.auth import start_session
from core.crypto import encrypt
from core.db.models import (
    FoundItem,
    LostReport,
    MatchCandidate,
    Notification,
    PublicAccount,
    ServiceCounter,
    TransitOperator,
)
from tests import factories
from tests.test_transfers import act_as


@pytest.fixture
async def world(db_session, redis, client, counter_staff):
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    here = await db_session.get(ServiceCounter, counter_staff.service_counter_id)
    asha = await factories.add(db_session, PublicAccount(email="asha@example.com"))
    asha_id = asha.id  # a refused request expires loaded rows
    await db_session.commit()

    class World:
        op: TransitOperator
        here: ServiceCounter

        async def pair(self, counter=None, item=None, report=None, **kwargs):
            """(candidate id, reference code) of a saved pair, waiting for staff by default."""
            found = await factories.add(
                db_session, factories.held_item(counter or here, counter_staff, **(item or {}))
            )
            fields = {"reporter_id": asha_id} | (report or {})
            lost = await factories.add(db_session, factories.open_report(op, **fields))
            fields = {"status": "awaiting_staff_check", "fused_score": 0.02} | kwargs
            pair = await factories.add(
                db_session,
                MatchCandidate(found_item_id=found.id, lost_report_id=lost.id, **fields),
            )
            ids = pair.id, found.reference_code
            await db_session.commit()
            return ids

        async def status(self, pair_id):
            query = select(MatchCandidate.status).where(MatchCandidate.id == pair_id)
            return await db_session.scalar(query)

        async def as_asha(self):
            account = await db_session.get(PublicAccount, asha_id)
            client.cookies["session"] = await start_session(redis, account, timedelta(hours=1))

    world = World()
    world.op, world.here = op, here
    return world


async def alerts_sent(db_session):
    return await db_session.scalar(
        select(func.count()).select_from(Notification).where(Notification.channel == "in_app")
    )


async def test_staff_see_pairs_at_their_counter_likeliest_first(client, db_session, world):
    now = datetime.now(UTC)
    reason = encrypt("Both are brown wallets.")
    low, _ = await world.pair(model_reason_encrypted=reason, report={"created_at": now})
    earlier = {"created_at": now - timedelta(days=1), "english_text": "Brown wallet"}
    high, code = await world.pair(fused_score=0.03, report=earlier)
    await world.pair(status="ruled_out_by_model")
    await world.pair(item={"missing_from_shelf_at": func.now()})
    elsewhere = await factories.add(db_session, factories.counter(world.op, "KSG-1"))
    await world.pair(counter=elsewhere)

    listed = (await client.get("/match-candidates")).json()

    assert [m["id"] for m in listed] == [str(high), str(low)]
    assert (listed[0]["reason"], listed[1]["reason"]) == (None, "Both are brown wallets.")
    assert [m["reported_after_hand_in"] for m in listed] == [False, True]
    assert listed[0]["reference_code"] == code
    assert listed[0]["report_text"] == "kala bag kho gaya, Rajiv Chowk pe"
    assert "asha" not in str(listed) and "email" not in str(listed)
    assert (await client.get("/staff/home")).json()["suggested_matches"] == 2


async def test_a_pair_follows_its_item_in_transit(client, db_session, redis, world):
    central = await factories.add(db_session, factories.counter(world.op, "KSG-1"))
    there = await factories.add(db_session, factories.staff(world.op, "counter_staff", central.id))
    moving = {
        "status": "in_transit",
        "destination_service_counter_id": central.id,
        "transfer_sent_at": func.now(),
    }
    pair, _ = await world.pair(item=moving)
    assert (await client.get("/match-candidates")).json() == []
    assert (await client.post(f"/match-candidates/{pair}/confirm")).status_code == 404
    assert await alerts_sent(db_session) == 0

    await act_as(client, db_session, redis, there)
    assert [m["id"] for m in (await client.get("/match-candidates")).json()] == [str(pair)]


async def test_confirming_tells_the_reporter_once(client, db_session, counter_staff, world):
    staff_id = counter_staff.id
    pair, _ = await world.pair()

    assert (await client.post(f"/match-candidates/{pair}/confirm")).status_code == 204

    row = await db_session.get(MatchCandidate, pair, populate_existing=True)
    assert (row.status, row.reviewed_by_staff_id) == ("released_to_reporter", staff_id)
    assert await alerts_sent(db_session) == 1
    for action in ("confirm", "dismiss"):  # decided already
        assert (await client.post(f"/match-candidates/{pair}/{action}")).status_code == 404
    assert await world.status(pair) == "released_to_reporter"
    assert (await client.get("/match-candidates")).json() == []


async def test_dismissing_tells_nobody(client, db_session, world):
    pair, _ = await world.pair()

    assert (await client.post(f"/match-candidates/{pair}/dismiss")).status_code == 204

    assert await world.status(pair) == "dismissed_by_staff"
    assert await alerts_sent(db_session) == 0


@pytest.mark.parametrize("closed", ["closed_report_ended", "ruled_out_by_model"])
async def test_a_closed_pair_cant_be_confirmed(client, db_session, world, closed):
    pair, _ = await world.pair(status=closed)
    assert (await client.post(f"/match-candidates/{pair}/confirm")).status_code == 404
    assert await alerts_sent(db_session) == 0


async def test_suggestions_are_for_staff_only(client, world):
    pair, _ = await world.pair()
    await world.as_asha()
    assert (await client.get("/match-candidates")).status_code == 401
    assert (await client.post(f"/match-candidates/{pair}/confirm")).status_code == 401


async def test_a_reporter_says_it_isnt_theirs(client, db_session, world):
    pair, code = await world.pair(status="released_to_reporter")
    second = await factories.add(  # two reports of one loss, both matched with the item
        db_session, factories.open_report(world.op, reporter_id=(await reporter(db_session, pair)))
    )
    item_id = await db_session.scalar(select(FoundItem.id).where(FoundItem.reference_code == code))
    twin = MatchCandidate(
        found_item_id=item_id, lost_report_id=second.id, status="released_to_reporter"
    )
    twin_id = (await factories.add(db_session, twin)).id
    other, _ = await world.pair(status="released_to_reporter")  # another item
    await db_session.commit()
    assert (await client.post(f"/items/{code}/not-mine")).status_code == 401  # staff
    await world.as_asha()
    assert (await client.get(f"/items/{code}")).json()["your_match"] == "possible"

    assert (await client.post(f"/items/{code}/not-mine")).status_code == 204

    assert (await client.get(f"/items/{code}")).json()["your_match"] == "not_mine"
    assert [await world.status(p) for p in (pair, twin_id, other)] == [
        "dismissed_by_reporter",
        "dismissed_by_reporter",
        "released_to_reporter",
    ]
    assert set(await db_session.scalars(select(LostReport.status))) == {"open"}
    assert (await client.post(f"/items/{code}/not-mine")).status_code == 404


async def reporter(db_session, pair_id) -> uuid.UUID:
    return await db_session.scalar(
        select(LostReport.reporter_id).join(MatchCandidate).where(MatchCandidate.id == pair_id)
    )


async def test_only_a_released_match_of_your_own_counts(client, db_session, redis, world):
    waiting, waiting_code = await world.pair()
    released, code = await world.pair(status="released_to_reporter")
    ravi = await factories.add(db_session, PublicAccount(email="ravi@example.com"))
    await db_session.commit()
    ravis_session = await start_session(redis, ravi, timedelta(hours=1))

    await world.as_asha()
    assert (await client.get(f"/items/{waiting_code}")).json()["your_match"] is None
    assert (await client.post(f"/items/{waiting_code}/not-mine")).status_code == 404
    client.cookies["session"] = ravis_session
    assert (await client.get(f"/items/{code}")).json()["your_match"] is None
    assert (await client.post(f"/items/{code}/not-mine")).status_code == 404
    client.cookies.clear()
    assert (await client.get(f"/items/{code}")).json()["your_match"] is None
    assert await world.status(released) == "released_to_reporter"
    assert await world.status(waiting) == "awaiting_staff_check"


async def test_an_alerted_reporter_still_sees_a_missing_or_delayed_item(client, db_session, world):
    _, code = await world.pair(status="released_to_reporter")
    other = await factories.add(db_session, factories.counter(world.op, "KSG-1"))
    other_id = other.id
    item = update(FoundItem).where(FoundItem.reference_code == code)
    await db_session.execute(item.values(missing_from_shelf_at=func.now()))
    await db_session.commit()
    client.cookies.clear()
    assert (await client.get(f"/items/{code}")).status_code == 404  # everyone else

    await world.as_asha()
    missing = (await client.get(f"/items/{code}")).json()
    assert (missing["staff_locating"], missing["delayed"]) == (True, False)
    overdue = {
        "missing_from_shelf_at": None,
        "status": "in_transit",
        "destination_service_counter_id": other_id,
        "transfer_sent_at": func.now() - timedelta(days=4),
    }
    await db_session.execute(item.values(**overdue))
    await db_session.commit()
    delayed = (await client.get(f"/items/{code}")).json()
    assert (delayed["staff_locating"], delayed["delayed"]) == (False, True)
    gone = {
        "status": "disposed",
        "status_reason": "x",
        "disposal_method": "other",
        "destination_service_counter_id": None,
        "transfer_sent_at": None,
    }
    await db_session.execute(item.values(**gone))
    await db_session.commit()
    assert (await client.get(f"/items/{code}")).status_code == 404
