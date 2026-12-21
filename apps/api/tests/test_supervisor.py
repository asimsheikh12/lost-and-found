from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, true, update

from core.db.models import (
    AccessEvent,
    Claim,
    FoundItem,
    PublicAccount,
    ServiceCounter,
    TransitOperator,
)
from core.lostfound import claims
from tests import factories
from tests.test_item_lifecycle import supervisor  # noqa: F401  (fixture)
from tests.test_staff_claims import APPROVE, make_claim, make_item
from tests.test_transfers import act_as


async def other_operators_item(db_session):
    op = await factories.add(db_session, factories.operator("Indian Railways"))
    counter = await factories.add(db_session, factories.counter(op, "NDLS-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))
    return await make_item(db_session, counter.id, staff)


async def test_the_overview_lists_stuck_items_and_misuse_at_every_operator(
    client,
    db_session,
    redis,
    counter_staff,
    supervisor,  # noqa: F811
):
    counter_id = counter_staff.service_counter_id
    missing, paused, unclaimed, sent, recent, busy, single, agreed = [
        await make_item(db_session, counter_id, counter_staff) for _ in range(8)
    ]
    elsewhere = await other_operators_item(db_session)
    near, far, slow = [await make_item(db_session, counter_id, counter_staff) for _ in range(3)]
    await db_session.execute(
        update(TransitOperator)
        .where(TransitOperator.id == counter_staff.transit_operator_id)
        .values(unclaimed_after_days=20)
    )
    # Unclaimed in 5 and 8 days, and the one already unclaimed: only the first is listed.
    for item, days in ((near, 15), (far, 12), (unclaimed, 40), (slow, 8)):
        then = func.now() - timedelta(days=days)
        await db_session.execute(
            update(FoundItem)
            .where(FoundItem.id == item.id)
            .values(handed_in_at=then, created_at=then)
        )
    counter = await db_session.get(ServiceCounter, counter_id)
    await factories.add(db_session, factories.draft_item(counter))
    # Not counted: a handover older than 30 days.
    decided = await make_claim(db_session, unclaimed, "old@example.com")
    await db_session.execute(
        update(Claim)
        .where(Claim.id == decided.id)
        .values(
            status="approved",
            closed_at=func.now() - timedelta(days=40),
            decided_by_staff_id=counter_staff.id,
            proof_items_checked=["photo_id"],
        )
    )
    for item in (missing, elsewhere):
        item.missing_from_shelf_at = func.now()
    paused.claims_paused_at = func.now()
    unclaimed.status = "unclaimed"
    await make_claim(db_session, sent, "waiting@example.com")
    gave_up = await factories.add(db_session, PublicAccount(email="gave.up@example.com"))
    closed = await claims.start_claim(db_session, sent.reference_code, gave_up)
    await claims.withdraw_claim(db_session, closed.id, gave_up)  # not waiting any more
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    office = await factories.add(db_session, factories.counter(op, "KSG-1"))
    for item, hours in ((sent, 73), (recent, 1)):
        await db_session.execute(
            update(FoundItem)
            .where(FoundItem.id == item.id)
            .values(
                status="in_transit",
                destination_service_counter_id=office.id,
                transfer_sent_at=func.now() - timedelta(hours=hours),
            )
        )
    walk_in = await factories.add(db_session, PublicAccount(email="walkin@example.com"))
    walk_in_id = walk_in.id
    for _ in range(2):
        claim = await claims.start_assisted_claim(
            db_session, busy.reference_code, counter_staff, true()
        )
        await claims.record_walk_in(db_session, claim.id, true(), walk_in.id)
        await db_session.execute(
            update(Claim)
            .where(Claim.id == claim.id)
            .values(
                status="rejected",
                rejection_reason_code="proof_did_not_match",
                closed_at=func.now(),
                decided_by_staff_id=counter_staff.id,
            )
        )
    await claims.start_assisted_claim(db_session, single.reference_code, counter_staff, true())
    agreed_id = (await make_claim(db_session, agreed, "owner@example.com")).id
    slow_id = (await make_claim(db_session, slow, "slow@example.com")).id
    approved = await make_claim(
        db_session, busy, "friend@example.com", recommendation="unlikely_owner"
    )
    approved_id = approved.id
    db_session.add_all(
        AccessEvent(
            staff_account_id=counter_staff.id,
            action=action,
            found_item_id=busy.id,
            claim_id=claim_id,
        )
        for action, claim_id in [
            ("viewed_photo", None),
            ("viewed_hidden_details", None),
            ("viewed_hidden_details", approved.id),  # inside a claim: not listed
            ("viewed_hidden_details_for_review", None),  # draft review: not listed
        ]
    )
    for item, days in ((busy, 3), (agreed, 1)):  # handed in this long before the handover
        await db_session.execute(
            update(FoundItem)
            .where(FoundItem.id == item.id)
            .values(
                handed_in_at=func.now() - timedelta(days=days),
                created_at=func.now() - timedelta(days=days),
            )
        )
    await db_session.commit()
    approve = APPROVE | {"decision_reason": "Knew the name"}
    assert (await client.post(f"/claims/{approved_id}/decision", json=approve)).status_code == 204
    assert (await client.post(f"/claims/{agreed_id}/decision", json=APPROVE)).status_code == 204
    assert (await client.post(f"/claims/{slow_id}/decision", json=APPROVE)).status_code == 204

    assert (await client.get("/supervisor/overview")).status_code == 403
    await act_as(client, db_session, redis, supervisor)
    page = (await client.get("/supervisor/overview")).json()

    refs = lambda rows: [r["reference_code"] for r in rows]  # noqa: E731
    assert set(refs(page["missing"])) == {missing.reference_code, elsewhere.reference_code}
    assert refs(page["paused"]) == [paused.reference_code]
    assert refs(page["unclaimed"]) == [unclaimed.reference_code]
    assert refs(page["near_unclaimed"]) == [near.reference_code]  # not the one due in 8 days
    assert page["counters"] == [
        {"counter_name": "KSG-1 counter", "held": 0, "drafts": 0},
        {"counter_name": "NDLS-1 counter", "held": 1, "drafts": 0},  # another operator's
        # Unclaimed and missing items count; ones in transit or returned don't.
        {"counter_name": "RCK-1 counter", "held": 6, "drafts": 1},
    ]
    [overdue] = page["overdue_transfers"]  # not the one sent an hour ago
    assert (overdue["reference_code"], overdue["open_claims"]) == (sent.reference_code, 1)
    assert page["assisted_by_item"] == [  # not the item with one walk-in claim
        {"reference_code": busy.reference_code, "summary": busy.public_summary, "claims": 2}
    ]
    assert page["assisted_by_staff"] == [{"username": counter_staff.username, "claims": 3}]
    assert page["assisted_by_account"] == [
        {"id": str(walk_in_id), "email": "w***@example.com", "claims": 2}
    ]
    [views] = page["views_outside_claims"]
    assert (views["username"], views["views"]) == (counter_staff.username, 2)
    [against] = page["approvals_against_recommendation"]  # not the likely owner's
    assert (against["recommendation"], against["decision_reason"]) == (
        "unlikely_owner",
        "Knew the name",
    )
    assert page["returns"]["returned"] == 3
    # Handed over after 1, 3 and 8 days: the median is 3 days, where the average would be 4.
    assert page["returns"]["median_hours"] == pytest.approx(72, abs=0.1)
    assert page["decisions_by_recommendation"] == [
        {"recommendation": "likely_owner", "approved": 2, "rejected": 0},
        {"recommendation": "unlikely_owner", "approved": 1, "rejected": 0},
        {"recommendation": None, "approved": 0, "rejected": 2},  # walk-in claims never answered
    ]


async def test_a_supervisor_adds_staff_who_can_sign_in_at_their_counter(
    client,
    db_session,
    redis,
    counter_staff,
    supervisor,  # noqa: F811
):
    counter_id = str(counter_staff.service_counter_id)
    elsewhere = str((await other_operators_item(db_session)).current_service_counter_id)
    await db_session.commit()
    new = {"username": " RCK.Priya ", "service_counter_id": counter_id}
    assert (await client.post("/supervisor/staff-accounts", json=new)).status_code == 403
    assert (await client.get("/supervisor/staff-accounts")).status_code == 403

    await act_as(client, db_session, redis, supervisor)
    page = (await client.get("/supervisor/staff-accounts")).json()
    assert {(c["id"], c["display_name"]) for c in page["counters"]} == {
        (counter_id, "RCK-1 counter"),
        (elsewhere, "NDLS-1 counter"),
    }
    assert len(page["staff"]) == 3  # one at each counter, and the supervisor

    made = await client.post("/supervisor/staff-accounts", json=new)
    assert made.status_code == 201 and made.json()["username"] == "rck.priya"
    again = await client.post("/supervisor/staff-accounts", json=new)
    assert again.status_code == 409
    nowhere = {"username": "ndls.amit", "service_counter_id": str(uuid4())}
    assert (await client.post("/supervisor/staff-accounts", json=nowhere)).status_code == 404
    railway = nowhere | {"service_counter_id": elsewhere}
    assert (await client.post("/supervisor/staff-accounts", json=railway)).status_code == 201
    for bad in ("boss@metro.example", "ab", "two words"):
        body = new | {"username": bad}
        assert (await client.post("/supervisor/staff-accounts", json=body)).status_code == 422

    me = await client.post("/auth/staff/login", json=made.json())
    assert (me.json()["role"], me.json()["counter_name"]) == ("counter_staff", "RCK-1 counter")


async def test_a_new_password_replaces_the_old_one_and_ends_its_sessions(
    client,
    db_session,
    redis,
    counter_staff,
    supervisor,  # noqa: F811
):
    staff_id, boss_id = counter_staff.id, supervisor.id
    await db_session.commit()
    old_cookie = client.cookies["session"]
    route = "/supervisor/staff-accounts/{}/new-password"
    assert (await client.post(route.format(staff_id))).status_code == 403

    await act_as(client, db_session, redis, supervisor)
    # A supervisor's password is an env var.
    assert (await client.post(route.format(boss_id))).status_code == 404
    first = (await client.post(route.format(staff_id))).json()
    second = (await client.post(route.format(staff_id))).json()

    db_session.expire_all()  # every real request has its own session; tests share one
    boss_cookie = client.cookies["session"]
    client.cookies["session"] = old_cookie
    assert (await client.get("/auth/staff/me")).status_code == 401
    assert (await client.post("/auth/staff/login", json=first)).status_code == 401
    assert (await client.post("/auth/staff/login", json=second)).status_code == 200

    client.cookies.clear()  # signing in added a second one
    client.cookies["session"] = boss_cookie
    response = await client.post(f"/supervisor/staff-accounts/{staff_id}/deactivate")
    assert response.status_code == 204
    assert (await client.post(route.format(staff_id))).status_code == 404


async def test_a_deactivated_staff_member_is_signed_out_at_once(
    client,
    db_session,
    redis,
    counter_staff,
    supervisor,  # noqa: F811
):
    staff_id, boss_id = counter_staff.id, supervisor.id
    staff_cookie = client.cookies["session"]
    await db_session.commit()

    await act_as(client, db_session, redis, supervisor)
    assert (
        await client.post(f"/supervisor/staff-accounts/{boss_id}/deactivate")
    ).status_code == 409
    assert (
        await client.post(f"/supervisor/staff-accounts/{uuid4()}/deactivate")
    ).status_code == 404
    assert (
        await client.post(f"/supervisor/staff-accounts/{staff_id}/deactivate")
    ).status_code == 204

    client.cookies["session"] = staff_cookie
    assert (await client.get("/auth/staff/me")).status_code == 401


async def test_a_supervisor_clears_a_flag_once(
    client,
    db_session,
    redis,
    counter_staff,
    supervisor,  # noqa: F811
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    here = await factories.add(
        db_session, PublicAccount(email="here@example.com", is_flagged_for_review=True)
    )
    await claims.start_claim(db_session, item.reference_code, here)
    here_id = here.id
    await db_session.commit()
    await act_as(client, db_session, redis, supervisor)

    [listed] = (await client.get("/supervisor/overview")).json()["flagged_accounts"]
    assert listed["email"] == "h***@example.com" and len(listed["claims"]) == 1

    assert (
        await client.post(f"/supervisor/public-accounts/{here_id}/clear-flag")
    ).status_code == 204
    assert (
        await client.post(f"/supervisor/public-accounts/{here_id}/clear-flag")
    ).status_code == 404

    account = await db_session.get(PublicAccount, here_id)
    await db_session.refresh(account)
    assert account.is_flagged_for_review is False and account.flag_cleared_at is not None
