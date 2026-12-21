import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.auth import start_session
from core.config import get_settings
from core.db.models import MatchCandidate, Notification, PublicAccount, StaffAccount
from core.lostfound import matching
from core.notify import alerts
from tests import factories
from tests.test_claim_flow import sign_in


@pytest.fixture
async def world(db_session):
    op = await factories.add(db_session, factories.operator())
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))
    asha = await factories.add(db_session, PublicAccount(email="asha@example.com"))

    class World:
        asha: PublicAccount
        staff: StaffAccount

        async def saved_match(self, verdict="same", runs=1, **report):
            """The item and report of a pair the matching job saved."""
            report = {"reporter_id": asha.id, "report_code": f"R{uuid.uuid4().hex[:6]}"} | report
            item = await factories.add(db_session, factories.held_item(counter, staff))
            lost = await factories.add(db_session, factories.open_report(op, **report))
            pair = matching._Pair(item, lost, 0.03)
            row = matching._row(pair, matching.STATUS_FOR_VERDICT[verdict], verdict, None)
            for _ in range(runs):
                await matching._save(db_session, [row])
            return item, lost

    world = World()
    world.asha, world.staff = asha, staff
    return world


@pytest.fixture
def mail(monkeypatch):
    class Mail:
        sent: list[tuple[str, str, str]] = []
        error: Exception | None = None

    mail = Mail()
    mail.sent = []

    async def send(to, subject, letter):
        if mail.error:
            raise mail.error
        mail.sent.append((to, subject, letter.text))

    monkeypatch.setattr(alerts, "send_email", send)
    return mail


async def rows(db_session, channel):
    query = select(Notification).where(Notification.channel == channel)
    return (await db_session.scalars(query.execution_options(populate_existing=True))).all()


async def test_a_released_match_alerts_the_reporter_once(db_session, world, mail):
    item, _ = await world.saved_match(runs=2, report_code="R3UQKUT")

    assert await alerts.send_due_emails(db_session) == 1
    assert await alerts.send_due_emails(db_session) == 0

    [(to, subject, body)] = mail.sent
    assert to == "asha@example.com"
    assert subject == "A possible match for your report R-3UQ-KUT"
    assert "Brown leather wallet" in body and "Staff will never ask you to pay" in body
    assert f"{get_settings().recovery_web_url}/items/{item.reference_code}\n" in body
    [email] = await rows(db_session, "email")
    assert email.delivery_status == "sent" and email.sent_at is not None
    [in_app] = await rows(db_session, "in_app")
    assert in_app.delivery_status == "sent" and in_app.read_at is None


@pytest.mark.parametrize("verdict", ["maybe", "different"])
async def test_only_a_released_match_alerts(db_session, world, verdict):
    await world.saved_match(verdict)
    assert await rows(db_session, "in_app") == []


async def test_a_walk_in_report_with_no_email_alerts_nobody(db_session, world):
    await world.saved_match(reporter_id=None, filed_by_staff_id=world.staff.id)
    assert await db_session.scalar(select(MatchCandidate.status)) == "released_to_reporter"
    assert await rows(db_session, "in_app") == []


async def test_a_failed_email_is_retried_later_and_gives_up_after_three_tries(
    db_session, world, mail
):
    await world.saved_match()
    mail.error = TimeoutError("to asha@example.com")

    async def made(ago):
        created = func.now() - ago
        await db_session.execute(update(Notification).values(created_at=created))
        await alerts.send_due_emails(db_session)
        [email] = await rows(db_session, "email")
        return email.failed_attempts, email.delivery_status

    assert await made(timedelta(0)) == (1, "pending")
    assert await made(timedelta(minutes=4)) == (1, "pending")  # not due yet
    assert await made(timedelta(minutes=6)) == (2, "pending")
    assert await made(timedelta(minutes=59)) == (2, "pending")
    assert await made(timedelta(minutes=61)) == (3, "failed")
    [email] = await rows(db_session, "email")
    assert email.last_error == "TimeoutError" and email.sent_at is None  # never the address
    mail.error = None
    assert await made(timedelta(days=1)) == (3, "failed")
    assert len(await rows(db_session, "in_app")) == 1  # the in-app alert is always there


async def test_one_bad_address_doesnt_stop_the_others(db_session, world, mail, monkeypatch):
    await world.saved_match()
    await world.saved_match()
    good = alerts.send_email
    calls = []

    async def first_fails(*args):
        calls.append(args)
        if len(calls) == 1:
            raise ValueError
        await good(*args)

    monkeypatch.setattr(alerts, "send_email", first_fails)

    assert await alerts.send_due_emails(db_session) == 1


async def test_alerts_show_on_me_until_they_are_read(client, db_session, redis, world):
    item, _ = await world.saved_match()
    await db_session.execute(
        update(Notification).values(created_at=datetime.now(UTC) - timedelta(days=1))
    )
    newer, _ = await world.saved_match()
    codes = [f"/items/{i.reference_code}" for i in (newer, item)]
    await db_session.commit()
    assert (await client.get("/notifications")).status_code == 401
    client.cookies["session"] = await start_session(redis, world.asha, timedelta(hours=1))

    listed = (await client.get("/notifications")).json()

    assert [a["link"] for a in listed] == codes and not any(a["is_read"] for a in listed)
    assert set(listed[0]) == {"id", "title", "body", "link", "created_at", "is_read"}
    read = f"/notifications/{listed[0]['id']}/read"
    assert (await client.post(read)).status_code == 204
    assert (await client.post(read)).status_code == 204  # opening it again is fine
    assert [a["is_read"] for a in (await client.get("/notifications")).json()] == [True, False]

    await sign_in(client, db_session, redis, "ravi@example.com")
    assert (await client.get("/notifications")).json() == []
    assert (await client.post(read)).status_code == 404


async def test_every_wording_fills_in_or_fails_loudly():
    with pytest.raises(KeyError):
        alerts.render("match_found", {"summary": "Wallet"})
    with pytest.raises(ValueError, match="no wording"):
        alerts.render("promo", {})


async def test_notify_checks_its_wording_and_uses_a_key_once(db_session, world):
    await world.saved_match()
    candidate_id = await db_session.scalar(select(MatchCandidate.id))
    key = f"match_found:{candidate_id}"
    data = {"report_code": "R-3UQ-KUT", "reference_code": "LF-1", "summary": "Wallet"}

    async def again(**fields):
        await alerts.notify(
            db_session,
            world.asha.id,
            "match_found",
            fields,
            dedupe_key=key,
            match_candidate_id=candidate_id,
        )

    await again(**data)
    assert len(await rows(db_session, "email")) == len(await rows(db_session, "in_app")) == 1
    with pytest.raises(KeyError):  # now, while it can be fixed, not when the email goes out
        await again(summary="Wallet")
