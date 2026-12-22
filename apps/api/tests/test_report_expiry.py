"""Reports that close, "Keep looking", claim reminders and what /me says about a report."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from core.db.models import (
    Claim,
    FoundItem,
    LostReport,
    MatchCandidate,
    Notification,
    PublicAccount,
    TransitOperator,
)
from core.lostfound import claims, expiry, reports
from core.lostfound.categories import CATEGORIES
from core.notify import alerts
from tests import factories
from tests.test_claim_flow import sign_in
from tests.test_staff_claims import make_claim, make_item

DAY = timedelta(days=1)


@pytest.fixture
async def op(db_session):
    return await factories.add(db_session, factories.operator())


@pytest.fixture
async def asha(client, db_session, redis):
    return await sign_in(client, db_session, redis, "asha@example.com")


async def told(db_session):
    """Every in-app message so far, as (template, title, body)."""
    rows = await db_session.scalars(
        select(Notification)
        .where(Notification.channel == "in_app")
        .order_by(Notification.message_template, Notification.dedupe_key)
    )
    messages = [(r, alerts.render(r.message_template, r.template_data)) for r in rows]
    return [(r.message_template, m.title, m.body) for r, m in messages]


async def ends_in(db_session, left, **fields):
    """Moves every open report's closing date to this far from now."""
    await db_session.execute(
        update(LostReport)
        .where(LostReport.status == "open")
        .values(expires_at=func.now() + left, **fields)
    )
    await db_session.commit()
    db_session.expire_all()


async def test_a_report_is_warned_about_once_then_closes(db_session, op, asha):
    report = await factories.add(
        db_session, factories.open_report(op, reporter_id=asha.id, category_slug="wallet")
    )
    report_id = report.id
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))
    item = await factories.add(db_session, factories.held_item(counter, staff))
    pair = {"found_item_id": item.id, "lost_report_id": report_id}
    await factories.add(db_session, MatchCandidate(**pair, status="released_to_reporter"))

    await ends_in(db_session, 3 * DAY + timedelta(minutes=1))
    assert await reports.expire_lost_reports(db_session) == 0
    assert await told(db_session) == []

    await ends_in(db_session, 3 * DAY)
    for _ in range(2):  # the job runs every night
        assert await reports.expire_lost_reports(db_session) == 0
    [(template, title, body)] = await told(db_session)
    assert template == "report_expiring" and "closes on" in title and "Keep looking" in body

    await ends_in(db_session, -timedelta(minutes=1))
    assert await reports.expire_lost_reports(db_session) == 1
    assert await reports.expire_lost_reports(db_session) == 0
    (template, _, body), _ = await told(db_session)
    assert template == "report_expired" and "Call your bank" in body
    assert await db_session.scalar(select(LostReport.status)) == "expired"
    assert await db_session.scalar(select(MatchCandidate.status)) == "closed_report_ended"


async def test_keep_looking_works_once_and_only_near_the_end(client, db_session, op, asha):
    op.lost_report_expires_after_days = 45
    report = await factories.add(db_session, factories.open_report(op, reporter_id=asha.id))
    path = f"/lost-reports/{report.id}/renew"

    async def mine():
        [shown] = (await client.get("/lost-reports/mine")).json()
        return shown

    await ends_in(db_session, 4 * DAY)
    assert (await mine())["can_renew"] is False
    assert (await client.post(path)).status_code == 404

    await ends_in(db_session, 2 * DAY)
    await reports.expire_lost_reports(db_session)
    before = await mine()
    assert before["can_renew"] is True
    assert (await client.post(path)).status_code == 204
    db_session.expire_all()
    after = await mine()
    moved = datetime.fromisoformat(after["expires_at"]) - datetime.fromisoformat(
        before["expires_at"]
    )
    assert moved == 45 * DAY and after["can_renew"] is False

    await ends_in(db_session, DAY)
    assert (await mine())["can_renew"] is False  # once only
    assert (await client.post(path)).status_code == 404
    await reports.expire_lost_reports(db_session)
    bodies = [body for _, _, body in await told(db_session)]
    assert len(bodies) == 2  # the new date gets its own warning, without the button
    assert sum("already been extended" in b for b in bodies) == 1


async def test_nobody_extends_someone_elses_report(client, db_session, redis, op, asha):
    report = await factories.add(db_session, factories.open_report(op, reporter_id=asha.id))
    path = f"/lost-reports/{report.id}/renew"
    await ends_in(db_session, DAY)

    await sign_in(client, db_session, redis, "ravi@example.com")

    assert (await client.post(path)).status_code == 404


async def test_a_walk_ins_report_closes_without_a_message(db_session, op):
    staff = await factories.add(db_session, factories.staff(op, "supervisor"))
    await factories.add(db_session, factories.open_report(op, filed_by_staff_id=staff.id))
    await ends_in(db_session, -DAY)

    assert await reports.expire_lost_reports(db_session) == 1
    assert await told(db_session) == []


async def test_a_report_with_an_open_claim_waits_for_it(db_session, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    claim = await make_claim(db_session, item, "asha@example.com")
    claim_id, claimant_id = claim.id, claim.claimant_id
    report = factories.open_report(
        await db_session.get_one(TransitOperator, counter_staff.transit_operator_id),
        reporter_id=claimant_id,
    )
    await factories.add(db_session, report)
    await db_session.execute(update(Claim).values(lost_report_id=report.id))

    await ends_in(db_session, DAY)
    await reports.expire_lost_reports(db_session)
    assert [t for t, _, _ in await told(db_session)] == ["report_expiring"]  # still warned

    await ends_in(db_session, -DAY)
    assert await reports.expire_lost_reports(db_session) == 0
    await db_session.execute(
        update(Claim)
        .where(Claim.id == claim_id)
        .values(status="expired_no_show", closed_at=func.now())
    )
    assert await reports.expire_lost_reports(db_session) == 1


async def test_claimants_are_reminded_once_per_deadline(db_session, counter_staff):
    shelf, away, missing = [
        await make_item(db_session, counter_staff.service_counter_id, counter_staff)
        for _ in range(3)
    ]
    ready = await make_claim(db_session, shelf, "ready@example.com")
    await make_claim(db_session, missing, "missing@example.com")
    silent = await factories.add(db_session, PublicAccount(email="silent@example.com"))
    unanswered = await claims.start_claim(db_session, away.reference_code, silent)
    await claims.start_assisted_claim(
        db_session, shelf.reference_code, counter_staff, FoundItem.id == shelf.id
    )  # a walk-in has no account to remind
    missing.missing_from_shelf_at = func.now()
    await db_session.commit()

    async def nightly(**ago):
        """The job, with every claim's clocks this many days back."""
        await db_session.execute(
            update(Claim).values({c: func.now() - n * DAY for c, n in ago.items()})
        )
        await expiry.expire_claims(db_session)
        await expiry.remind_claimants(db_session)
        return [title for t, title, _ in await told(db_session) if t == "claim_reminder"]

    assert await nightly(created_at=4, ready_for_collection_at=9) == []
    first = await nightly(created_at=5, ready_for_collection_at=10)
    assert len(first) == 2
    assert first[0].startswith("Answer the questions") and first[1].startswith("Collect by")
    assert len(await nightly()) == 2  # the next night adds nothing
    again = await nightly(created_at=6, ready_for_collection_at=11)  # the item came back later
    assert len(again) == 3 and sum(t.startswith("Collect by") for t in again) == 2
    last = await nightly(created_at=8, ready_for_collection_at=15)
    assert len(last) == 3  # closed, so there's nothing to remind them of
    for claim, status in ((ready, "expired_no_show"), (unanswered, "expired_unanswered")):
        assert await db_session.scalar(select(Claim.status).where(Claim.id == claim.id)) == status


async def test_me_shows_whats_behind_an_open_report(client, db_session, op, asha):
    now = datetime.now(UTC).replace(microsecond=0)
    rck = await factories.add(db_session, factories.counter(op, "RCK-1"))
    hks = await factories.add(db_session, factories.counter(op, "HKS-1"))
    staff = await factories.add(db_session, factories.staff(op, "supervisor"))
    other_op = await factories.add(db_session, factories.operator("Mumbai Metro"))
    bkc = await factories.add(db_session, factories.counter(other_op, "BKC-1"))
    filed = now - 2 * DAY
    report = factories.open_report(
        op,
        reporter_id=asha.id,
        category_slug="phone",
        created_at=filed,
        lost_on=filed.date(),
    )
    await factories.add(db_session, report)

    async def item(counter, at, matched_at=None, **fields):
        row = factories.held_item(
            counter, staff, handed_in_at=at, created_at=at, matched_at=matched_at, **fields
        )
        await factories.add(db_session, row)

    async def checks():
        await db_session.commit()
        [shown] = (await client.get("/lost-reports/mine")).json()
        assert shown["next_steps"] == list(CATEGORIES["phone"].next_steps)
        return shown["checks"]

    # Compared when it was handed in, before the report: says nothing about the report.
    await item(rck, filed - timedelta(hours=1), filed - timedelta(minutes=50))
    first = await checks()
    assert (first["items"], first["counters"], first["last_checked_at"]) == (1, 1, None)
    report.matched_at = filed + timedelta(minutes=5)
    first = await checks()
    assert datetime.fromisoformat(first["last_checked_at"]) == filed + timedelta(minutes=5)

    await item(hks, now - DAY, now - DAY)
    await item(hks, now - 9 * DAY)  # before the item was lost
    await item(bkc, now - DAY, now - DAY)  # another network counts too
    draft = factories.draft_item(hks, handed_in_at=now, created_at=now)
    await factories.add(db_session, draft)
    latest = await checks()
    assert (latest["items"], latest["counters"]) == (3, 3)
    assert datetime.fromisoformat(latest["last_checked_at"]) == now - DAY


async def test_me_says_what_else_to_do_once_a_report_expired(client, db_session, op, asha):
    for status in ("expired", "withdrawn"):
        row = factories.open_report(
            op, reporter_id=asha.id, status=status, closed_at=func.now(), category_slug=None
        )
        await factories.add(db_session, row)
    await db_session.commit()

    shown = {r["status"]: r for r in (await client.get("/lost-reports/mine")).json()}

    assert shown["expired"]["next_steps"] == list(CATEGORIES["other"].next_steps)
    assert shown["withdrawn"]["next_steps"] == [] and shown["expired"]["checks"] is None
