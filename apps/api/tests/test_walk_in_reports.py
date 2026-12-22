"""Lost reports staff file for walk-ins, and the supervisor's lists about reports and alerts."""

import re
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from app import auth
from core.db.models import (
    Claim,
    LostReport,
    MatchCandidate,
    Notification,
    PublicAccount,
    TransitOperator,
)
from tests import factories
from tests.test_claim_flow import sign_in
from tests.test_item_lifecycle import supervisor  # noqa: F401  (fixture)
from tests.test_lost_reports import TODAY, add_reports
from tests.test_messages import inbox  # noqa: F401  (fixture)
from tests.test_staff_claims import APPROVE, make_item
from tests.test_transfers import act_as

TYPED = {"text": "kala bag, andar laptop tha", "lost_on": str(TODAY), "lost_location": ""}
EMAIL = "asha@example.com"


@pytest.fixture
def codes(monkeypatch):
    """Counter codes emailed so far, newest last."""
    sent: list[str] = []

    async def send(to, subject, body):
        sent.append(re.findall(r"\d{6}", subject)[0])

    monkeypatch.setattr(auth, "send_email", send)
    return sent


@pytest.fixture
async def walk_in(client, db_session, counter_staff):
    """An open walk-in report: its id, its code and what the API says about it."""
    op = await db_session.get_one(TransitOperator, counter_staff.transit_operator_id)
    report = await factories.add(
        db_session,
        factories.open_report(
            op,
            filed_by_staff_id=counter_staff.id,
            report_code="R4MX9TP",
            expires_at=func.now() + timedelta(days=40),
        ),
    )
    await db_session.commit()

    class WalkIn:
        id = report.id
        operator = op

        async def post(self, action, body=None):
            return (await client.post(f"/lost-reports/{self.id}/{action}", json=body)).status_code

        async def match(self, item, status="released_to_reporter"):
            pair = MatchCandidate(found_item_id=item.id, lost_report_id=self.id, status=status)
            await factories.add(db_session, pair)
            await db_session.commit()

        async def view(self):
            db_session.expire_all()
            response = await client.get("/lost-reports/lookup", params={"code": " r-4mx-9tp"})
            assert response.status_code == 200
            return response.json()

    return WalkIn()


async def elsewhere(db_session):
    """Staff of another operator."""
    op = await factories.add(db_session, factories.operator("Indian Railways"))
    counter = await factories.add(db_session, factories.counter(op, "NDLS-1"))
    return await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))


async def test_staff_file_a_report_on_their_own_operator(client, db_session, queue, counter_staff):
    other = await elsewhere(db_session)
    body = TYPED | {"transit_operator_id": str(other.transit_operator_id)}  # ignored

    response = await client.post("/lost-reports/assisted", json=body)

    assert response.status_code == 201
    report = await db_session.scalar(select(LostReport))
    assert report.transit_operator_id == counter_staff.transit_operator_id
    assert (report.filed_by_staff_id, report.reporter_id) == (counter_staff.id, None)
    assert queue.jobs == [("extract_lost_report", (str(report.id),), {})]
    code = response.json()["report_code"]
    view = (await client.get("/lost-reports/lookup", params={"code": code})).json()
    assert view["status"] == "processing" and view["counter_phone"] == "011-23417910"
    closes = datetime.fromisoformat(view["closes_at"]) - datetime.fromisoformat(view["filed_at"])
    assert closes == timedelta(days=45)  # printed on the slip before the report has been read


async def test_passengers_cant_use_the_staff_routes(client, db_session, redis, walk_in):
    await sign_in(client, db_session, redis, "ravi@example.com")

    assert (await client.post("/lost-reports/assisted", json=TYPED)).status_code == 401
    lookup = await client.get("/lost-reports/lookup", params={"code": "R4MX9TP"})
    assert lookup.status_code == 401
    for action in ("withdraw", "renew"):  # nor manage a walk-in's report with their own buttons
        assert await walk_in.post(action) == 404


async def test_lookup_shows_released_matches_and_where_they_are(db_session, counter_staff, walk_in):
    op = walk_in.operator
    here = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    far_counter = await factories.add(db_session, factories.counter(op, "HKS-1"))
    far = await make_item(db_session, far_counter.id, counter_staff)
    far.missing_from_shelf_at = func.now()
    unsure = await make_item(db_session, far_counter.id, counter_staff)
    await walk_in.match(here)
    await walk_in.match(far)
    await walk_in.match(unsure, "awaiting_staff_check")
    here_ref, far_ref = here.reference_code, far.reference_code

    matches = {m["reference_code"]: m for m in (await walk_in.view())["matches"]}

    assert set(matches) == {here_ref, far_ref}
    assert matches[here_ref]["at_my_counter"] and not matches[here_ref]["staff_locating"]
    assert matches[far_ref]["counter_name"] == "HKS-1 counter"
    assert matches[far_ref]["staff_locating"] and not matches[far_ref]["at_my_counter"]


async def test_a_supervisor_picks_the_network_and_can_open_the_report(
    client,
    db_session,
    redis,
    supervisor,  # noqa: F811
):
    other = await elsewhere(db_session)
    network = str(other.transit_operator_id)
    await db_session.commit()
    await act_as(client, db_session, redis, supervisor)

    for choice in (None, str(uuid4())):
        body = TYPED | {"transit_operator_id": choice}
        assert (await client.post("/lost-reports/assisted", json=body)).status_code == 404

    body = TYPED | {"transit_operator_id": network}
    response = await client.post("/lost-reports/assisted", json=body)
    assert response.status_code == 201
    report = await db_session.scalar(select(LostReport))
    assert str(report.transit_operator_id) == network
    code = response.json()["report_code"]
    assert (await client.get("/lost-reports/lookup", params={"code": code})).status_code == 200


async def test_reports_never_cross_operators(client, db_session, redis, counter_staff, walk_in):
    other = await elsewhere(db_session)
    await db_session.commit()
    await act_as(client, db_session, redis, other)

    lookup = await client.get("/lost-reports/lookup", params={"code": "R-4MX-9TP"})
    assert lookup.status_code == 404
    for action, body in (
        ("staff-renew", None),
        ("staff-withdraw", None),
        ("attach-email/code", {"email": EMAIL}),
    ):
        assert await walk_in.post(action, body) == 404


async def test_staff_extend_once_at_any_time_and_withdraw(client, db_session, walk_in):
    before = await walk_in.view()
    assert before["can_renew"] is True  # 40 days left: a walk-in gets no warning to wait for

    assert await walk_in.post("staff-renew") == 204
    after = await walk_in.view()
    assert after["can_renew"] is False and after["closes_at"] > before["closes_at"]
    assert await walk_in.post("staff-renew") == 404

    assert await walk_in.post("staff-withdraw") == 204
    assert (await walk_in.view())["status"] == "withdrawn"
    assert await walk_in.post("staff-withdraw") == 404
    assert await walk_in.post("attach-email/code", {"email": EMAIL}) == 404


async def test_staff_only_read_a_passengers_own_report(client, db_session, walk_in):
    asha = await factories.add(db_session, PublicAccount(email=EMAIL))
    await db_session.execute(update(LostReport).values(reporter_id=asha.id, filed_by_staff_id=None))
    await db_session.commit()

    view = await walk_in.view()

    assert view["email"] == "a***@example.com" and view["can_renew"] is False
    assert await walk_in.post("staff-renew") == 404
    assert await walk_in.post("staff-withdraw") == 404


async def test_adding_an_email_hands_over_the_report_and_its_alerts(
    client,
    db_session,
    redis,
    counter_staff,
    walk_in,
    codes,
    inbox,  # noqa: F811
):
    released = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    unsure = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    ref = released.reference_code
    await walk_in.match(released)
    await walk_in.match(unsure, "awaiting_staff_check")

    assert await walk_in.post("attach-email/code", {"email": EMAIL}) == 204
    wrong = "000000" if codes[-1] != "000000" else "111111"
    assert await walk_in.post("attach-email", {"email": EMAIL, "code": wrong}) == 401
    assert (await walk_in.view())["email"] is None
    assert await walk_in.post("attach-email", {"email": EMAIL, "code": codes[-1]}) == 204

    [(template, message)] = await inbox(EMAIL)
    assert template == "match_found" and message.link == f"/items/{ref}"
    assert (await walk_in.view())["email"] == "a***@example.com"
    # theirs now: nobody can move it to another email
    assert await walk_in.post("attach-email/code", {"email": "x@example.com"}) == 404
    asha = await db_session.scalar(select(PublicAccount).where(PublicAccount.email == EMAIL))
    await act_as(client, db_session, redis, asha)
    [mine] = (await client.get("/lost-reports/mine")).json()
    assert mine["report_code"] == "R-4MX-9TP"


async def test_the_report_limit_applies_when_an_email_is_added(client, db_session, walk_in, codes):
    asha = await factories.add(db_session, PublicAccount(email=EMAIL))
    await add_reports(db_session, walk_in.operator, asha, "open", "open", "open")
    path = f"/lost-reports/{walk_in.id}/attach-email"
    assert await walk_in.post("attach-email/code", {"email": EMAIL}) == 204

    response = await client.post(path, json={"email": EMAIL, "code": codes[-1]})

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "open_report_limit"
    assert detail["message"].count("R-") == 3  # so they know which ones they could withdraw
    assert (await walk_in.view())["email"] is None


async def test_a_walk_ins_claim_closes_their_report(
    client, db_session, redis, counter_staff, walk_in
):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    ref = item.reference_code
    closed = factories.open_report(
        walk_in.operator,
        filed_by_staff_id=counter_staff.id,
        report_code="RCLOSED",
        status="expired",
        closed_at=func.now(),
    )
    await factories.add(db_session, closed)
    theirs = await elsewhere(db_session)
    other_op = await db_session.get_one(TransitOperator, theirs.transit_operator_id)
    foreign = factories.open_report(other_op, filed_by_staff_id=theirs.id, report_code="RELSEWH")
    await factories.add(db_session, foreign)
    await db_session.commit()
    claim_id = (await client.post(f"/found-items/{ref}/assisted-claims", json={})).json()["id"]

    async def link(code):
        body = {"report_code": code}
        return (await client.post(f"/claims/{claim_id}/staff-report", json=body)).status_code

    async def linked():
        return (await client.get(f"/staff/claims/{claim_id}")).json()["report_code"]

    for refused in ("RCLOSED", "R-XXX-XXX"):
        assert await link(refused) == 409
    assert await link("RELSEWH") == 204  # it can name another network
    assert await link(" r-4mx-9tp ") == 204 and await linked() == "R-4MX-9TP"
    assert await link("") == 204 and await linked() is None
    assert await link("R4MX9TP") == 204

    await db_session.execute(update(Claim).values(status="awaiting_staff_decision"))
    await db_session.commit()
    approved = await client.post(f"/claims/{claim_id}/decision", json=APPROVE)
    assert approved.status_code == 204
    assert (await walk_in.view())["status"] == "resolved"
    assert await link("") == 409  # decided, so it stays as it was


async def test_the_supervisor_sees_walk_in_reports_alerts_and_failed_emails(
    client,
    db_session,
    redis,
    counter_staff,
    supervisor,  # noqa: F811
    walk_in,
):
    asha = await factories.add(db_session, PublicAccount(email=EMAIL))
    other = await elsewhere(db_session)
    other_op = await db_session.get_one(TransitOperator, other.transit_operator_id)

    async def alert(op, staff, pair_status, days_ago=0, email_status="sent"):
        """An alert about an item and a report of one operator."""
        item = await make_item(db_session, staff.service_counter_id, staff)
        report = await factories.add(db_session, factories.open_report(op, reporter_id=asha.id))
        pair = MatchCandidate(found_item_id=item.id, lost_report_id=report.id, status=pair_status)
        await factories.add(db_session, pair)
        for channel, status in (("in_app", "sent"), ("email", email_status)):
            row = Notification(
                public_account_id=asha.id,
                channel=channel,
                message_template="match_found",
                template_data={},
                match_candidate_id=pair.id,
                dedupe_key=str(pair.id),
                delivery_status=status,
                last_error="TimeoutError" if status == "failed" else None,
                created_at=datetime.now(UTC) - timedelta(days=days_ago),
            )
            await factories.add(db_session, row)
        return item, report

    op = walk_in.operator
    item, report = await alert(op, counter_staff, "released_to_reporter", email_status="failed")
    await alert(op, counter_staff, "dismissed_by_reporter")
    await alert(op, counter_staff, "dismissed_by_reporter", days_ago=31, email_status="failed")
    await alert(other_op, other, "dismissed_by_reporter", email_status="failed")
    await factories.add(db_session, factories.open_report(other_op, filed_by_staff_id=other.id))
    old = factories.open_report(
        op, filed_by_staff_id=counter_staff.id, created_at=datetime.now(UTC) - timedelta(days=31)
    )
    await factories.add(db_session, old)
    expired = await factories.add(db_session, factories.open_report(op, reporter_id=asha.id))
    about_report = Notification(
        public_account_id=asha.id,
        channel="email",
        message_template="report_expired",
        template_data={},
        lost_report_id=expired.id,
        dedupe_key="r",
        delivery_status="failed",
        created_at=datetime.now(UTC) - timedelta(days=1),
    )
    await factories.add(db_session, about_report)
    await db_session.commit()
    await act_as(client, db_session, redis, supervisor)

    overview = (await client.get("/supervisor/overview")).json()

    filed = {row["username"]: row["reports"] for row in overview["reports_by_staff"]}
    assert filed == {counter_staff.username: 1, other.username: 1}  # both networks
    assert overview["alerts"] == {"sent": 3, "not_mine": 2}
    failed = overview["failed_emails"]
    assert len(failed) == 3
    [first] = [f for f in failed if f["reference_code"] == item.reference_code]
    [second] = [f for f in failed if f["message"] == "report_expired"]
    assert first["error"] == "TimeoutError"
    assert first["email"] == "a***@example.com"
    assert first["code"].replace("-", "") == report.report_code
    assert second["reference_code"] is None
