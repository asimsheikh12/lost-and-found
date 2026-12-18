"""A passenger can delete their account (section 16)."""

import uuid

from sqlalchemy import func, select, update

from core.db.models import (
    AssistantConversation,
    Claim,
    LostReport,
    MatchCandidate,
    Notification,
    PublicAccount,
)
from core.lostfound.codes import mask_email
from tests import factories
from tests.test_claim_flow import sign_in
from tests.test_staff_claims import make_claim, make_item


async def test_deleting_erases_what_they_wrote_and_signs_them_out(client, db_session, redis):
    me = await sign_in(client, db_session, redis, "asha@example.com")
    op = await factories.add(db_session, factories.operator())
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))
    item = await factories.add(db_session, factories.held_item(counter, staff))
    report = await factories.add(db_session, factories.open_report(op, reporter_id=me.id))
    closed = factories.open_report(op, reporter_id=me.id, status="expired", closed_at=func.now())
    closed = await factories.add(db_session, closed)
    match = MatchCandidate(
        found_item_id=item.id, lost_report_id=report.id, status="released_to_reporter"
    )
    await factories.add(db_session, match)
    other = await factories.add(db_session, PublicAccount(email="ravi@example.com"))
    await factories.add(db_session, AssistantConversation(public_account_id=me.id))
    theirs = await factories.add(db_session, factories.open_report(op, reporter_id=other.id))
    alert = {"channel": "email", "message_template": "report_expired", "template_data": {}}
    for account, about in ((me, report), (other, theirs)):
        message = Notification(
            public_account_id=account.id,
            lost_report_id=about.id,
            dedupe_key=f"{about.id}",
            delivery_status="pending",
            **alert,
        )
        await factories.add(db_session, message)
    await db_session.commit()

    assert (await client.delete("/auth/public/me")).status_code == 204

    assert (await client.get("/auth/public/me")).status_code == 401
    for row in (me, report, closed, match):
        await db_session.refresh(row)
    assert (me.email, me.is_email_verified) == (f"deleted-{me.id}", False)
    assert me.deleted_at is not None
    for row in (report, closed):
        assert (row.original_text, row.english_text, row.search_text) == (None, None, None)
    assert report.status == "withdrawn" and closed.status == "expired"
    assert match.status == "closed_report_ended"
    mine = Notification.public_account_id == me.id
    assert await db_session.scalar(select(func.count()).where(mine)) == 0
    assert await db_session.scalar(select(AssistantConversation.id)) is None
    # Nobody else's
    assert await db_session.scalar(select(func.count()).select_from(Notification)) == 1
    assert (await db_session.get(LostReport, theirs.id)).original_text is not None

    # The same email starts again with a new account
    await sign_in(client, db_session, redis, "asha@example.com")
    assert (await client.get("/auth/public/me")).json()["email"] == "asha@example.com"


async def test_an_old_session_on_another_device_stops_working(client, db_session, redis):
    me = (await sign_in(client, db_session, redis, "asha@example.com")).id  # read before the update
    phone = client.cookies["session"]
    await sign_in(client, db_session, redis, "ravi@example.com")  # some other session cookie
    await db_session.execute(
        update(PublicAccount).where(PublicAccount.id == me).values(deleted_at=func.now())
    )
    await db_session.commit()  # a refused request rolls back
    client.cookies["session"] = phone
    assert (await client.get("/auth/public/me")).status_code == 401
    assert (await client.get("/claims/mine")).status_code == 401


async def test_an_open_claim_must_close_first(client, db_session, redis, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    claim = await make_claim(db_session, item, f"{uuid.uuid4()}@example.com")
    me = await db_session.get(PublicAccount, claim.claimant_id)
    claim_id = claim.id  # the refused request rolls back, which empties the loaded rows
    await db_session.commit()
    await sign_in_as(client, redis, me)

    refused = await client.delete("/auth/public/me")
    assert refused.status_code == 409 and "still open" in refused.json()["detail"]
    assert (await client.get("/auth/public/me")).status_code == 200

    await db_session.execute(
        update(Claim).where(Claim.id == claim_id).values(status="withdrawn", closed_at=func.now())
    )
    await db_session.commit()
    assert (await client.delete("/auth/public/me")).status_code == 204


async def test_a_claim_taken_for_them_at_the_counter_counts_too(
    client, db_session, redis, counter_staff
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    claim = await make_claim(db_session, item, f"{uuid.uuid4()}@example.com")
    walk_in = await factories.add(db_session, PublicAccount(email="walkin@example.com"))
    await db_session.execute(
        update(Claim)
        .where(Claim.id == claim.id)
        .values(
            claimant_id=None,
            assisted_by_staff_id=counter_staff.id,
            walk_in_public_account_id=walk_in.id,
        )
    )
    await db_session.commit()
    await sign_in_as(client, redis, walk_in)
    assert (await client.delete("/auth/public/me")).status_code == 409


def test_staff_see_a_deleted_account_as_deleted():
    assert mask_email("asha.verma@example.com") == "a***@example.com"
    assert mask_email(f"deleted-{uuid.uuid4()}") == "deleted account"


async def sign_in_as(client, redis, account):
    from datetime import timedelta

    from app.auth import start_session

    client.cookies["session"] = await start_session(redis, account, timedelta(hours=1))
