"""Who gets which message, and linking a claim to the report it's for."""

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
    StaffAccount,
    TransitOperator,
)
from core.lostfound import claims, expiry, judging, messages
from core.notify import alerts
from tests import factories
from tests.test_alerts import mail  # noqa: F401  (fixture)
from tests.test_claim_flow import sign_in
from tests.test_staff_claims import APPROVE, REJECT, make_claim, make_item
from tests.test_transfers import act_as, central  # noqa: F401  (fixture)


@pytest.fixture
async def world(client, db_session, redis, counter_staff):
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    boss = await factories.add(db_session, factories.staff(op, "supervisor"))
    await db_session.commit()

    class World:
        staff = counter_staff
        boss: StaffAccount

        async def item(self, **fields):
            item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
            for name, value in fields.items():
                setattr(item, name, value)
            await db_session.commit()
            return item

        async def report(self, email, item=None, pair="released_to_reporter", **fields):
            """An open report of this account, matched with `item` if given."""
            account = await db_session.scalar(
                select(PublicAccount).where(PublicAccount.email == email)
            ) or await factories.add(db_session, PublicAccount(email=email))
            report = await factories.add(
                db_session, factories.open_report(op, reporter_id=account.id, **fields)
            )
            if item:
                await self.match(item, report, pair)
            await db_session.commit()
            return report

        async def match(self, item, report, status="released_to_reporter"):
            pair = MatchCandidate(found_item_id=item.id, lost_report_id=report.id, status=status)
            await factories.add(db_session, pair)

        async def post(self, path, body=None, *, by=None):
            await act_as(client, db_session, redis, by or counter_staff)
            response = await client.post(path, json=body)
            assert response.status_code == 204, response.text

        async def approve(self, claim_id):
            await self.post(f"/claims/{claim_id}/decision", APPROVE)

    world = World()
    world.boss = boss
    return world


@pytest.fixture
def inbox(db_session):
    """Everything an account was told since the last look, as (template, message) pairs."""
    seen = set()

    async def read(email):
        rows = await db_session.scalars(
            select(Notification)
            .join(PublicAccount)
            .where(PublicAccount.email == email, Notification.channel == "in_app")
            .order_by(Notification.created_at, Notification.message_template)
        )
        new = [r for r in rows if r.id not in seen]
        seen.update(r.id for r in new)
        return [
            (r.message_template, alerts.render(r.message_template, r.template_data)) for r in new
        ]

    return read


def templates(told):
    return [template for template, _ in told]


async def value(db_session, column, row_id):
    return await db_session.scalar(select(column).where(column.class_.id == row_id))


async def test_a_handover_to_someone_else_says_so(db_session, world, inbox):
    item = await world.item()
    item.public_summary = "Black backpack with a zip pocket. No brand logo."
    claim = await make_claim(db_session, item, "winner@example.com")
    claim.nominated_collector_name = "Asha Rao"

    await world.approve(claim.id)

    [(_, told)] = await inbox("winner@example.com")
    assert "by the person you named" in told.body and "Asha" not in told.body
    # On its own line, not run into a sentence.
    assert told.details["Item"] == "Black backpack with a zip pocket. No brand logo"


async def test_a_handover_tells_the_winner_the_others_and_alerted_reporters(
    db_session, world, inbox
):
    item = await world.item()
    winner = await make_claim(db_session, item, "winner@example.com")
    loser = await make_claim(db_session, item, "loser@example.com")
    await world.report("loser@example.com", item)
    reported = await world.report("reporter@example.com", item)
    await world.report("unsure@example.com", item, "awaiting_staff_check")

    await world.approve(winner.id)

    [(template, told)] = await inbox("winner@example.com")
    assert template == "claim_update" and told.title.startswith("Your item has been returned")
    assert "the person you named" not in told.body
    assert "155370" in told.body  # for someone whose claim was collected by a stranger
    [(template, told)] = await inbox("loser@example.com")  # not match_closed as well
    assert template == "claim_update" and told.link == f"/claims/{loser.id}"
    assert "handed over at the counter" in told.body and "155370" in told.body
    [(template, told)] = await inbox("reporter@example.com")
    assert template == "match_closed" and told.link == "/me" and "stays open" in told.body
    assert await value(db_session, LostReport.status, reported.id) == "open"
    assert await inbox("unsure@example.com") == []  # they were never told of a match


async def test_a_handover_resolves_the_claims_report(client, db_session, redis, world, inbox):
    item, other = await world.item(), await world.item()
    asha = await sign_in(client, db_session, redis, "asha@example.com")
    report = await world.report("asha@example.com", item)
    await world.match(other, report)
    second = await world.report("asha@example.com")  # for something else she lost
    claim = await claims.start_claim(db_session, item.reference_code, asha)
    assert claim.lost_report_id == report.id  # matched with the item, so nobody is asked
    await db_session.execute(
        update(Claim).values(status="awaiting_staff_decision", answers_submitted_at=func.now())
    )
    await db_session.commit()

    await world.approve(claim.id)

    assert await value(db_session, LostReport.status, report.id) == "resolved"
    assert await value(db_session, LostReport.status, second.id) == "open"
    pairs = dict(
        (
            await db_session.execute(
                select(MatchCandidate.found_item_id, MatchCandidate.status).where(
                    MatchCandidate.lost_report_id == report.id
                )
            )
        ).all()
    )
    assert pairs == {item.id: "confirmed_by_claim", other.id: "closed_report_ended"}
    assert templates(await inbox("asha@example.com")) == ["claim_update"]


@pytest.mark.parametrize(
    ("report_status", "pair_status", "expected"),
    [
        ("open", None, ("resolved", "confirmed_by_claim")),  # matching never found the pair
        ("open", "dismissed_by_reporter", ("resolved", "dismissed_by_reporter")),
        ("withdrawn", None, ("withdrawn", None)),
    ],
)
async def test_resolving_a_report_respects_what_the_passenger_said(
    db_session, world, report_status, pair_status, expected
):
    item = await world.item()
    claim = await make_claim(db_session, item, "asha@example.com")
    report = await world.report("asha@example.com", pair_status and item, pair_status)
    closed_at = None if report_status == "open" else func.now()
    await db_session.execute(update(LostReport).values(status=report_status, closed_at=closed_at))
    await db_session.execute(update(Claim).values(lost_report_id=report.id))
    await db_session.commit()

    await world.approve(claim.id)

    pair = await db_session.scalar(select(MatchCandidate.status))
    assert (await value(db_session, LostReport.status, report.id), pair) == expected


async def test_a_refused_handover_leaves_the_report_open(client, db_session, redis, world):
    item = await world.item()
    claim = await make_claim(db_session, item, "asha@example.com")
    report = await world.report("asha@example.com", item)
    claim_id, report_id = claim.id, report.id
    await db_session.execute(update(Claim).values(lost_report_id=report_id))
    await db_session.execute(update(FoundItem).values(missing_from_shelf_at=func.now()))
    await db_session.commit()

    response = await client.post(f"/claims/{claim_id}/decision", json=APPROVE)

    assert response.status_code == 409
    assert await value(db_session, LostReport.status, report_id) == "open"


async def test_someone_who_collected_through_staff_is_told_so(
    client, db_session, redis, world, inbox
):
    item = await world.item()
    online = await make_claim(db_session, item, "asha@example.com")
    report = await world.report("asha@example.com", item)
    walk_in = await claims.start_assisted_claim(
        db_session, item.reference_code, world.staff, FoundItem.id == item.id
    )
    asha = await db_session.get_one(PublicAccount, online.claimant_id)
    walk_in.walk_in_public_account_id = asha.id
    online.lost_report_id = report.id
    walk_in.status = "awaiting_staff_decision"
    await db_session.commit()

    await world.approve(walk_in.id)

    [(template, told)] = await inbox("asha@example.com")
    assert template == "claim_update" and "You collected this item" in told.body
    assert "contact" not in told.body
    assert await value(db_session, LostReport.status, report.id) == "resolved"
    view = await claims.claim_for_claimant(db_session, online.id, asha, datetime.now(UTC))
    assert view is not None
    assert view["closed_reason"] == "You collected this item at the counter."
    assert view["help_contact"] is None


async def test_a_collector_with_only_a_report_isnt_told_the_item_is_gone(db_session, world, inbox):
    item = await world.item()
    report = await world.report("asha@example.com", item)
    walk_in = await claims.start_assisted_claim(
        db_session, item.reference_code, world.staff, FoundItem.id == item.id
    )
    walk_in.walk_in_public_account_id = report.reporter_id
    walk_in.status = "awaiting_staff_decision"
    await db_session.commit()

    await world.approve(walk_in.id)

    assert await inbox("asha@example.com") == []


@pytest.mark.parametrize(
    ("method", "says"), [("auction", "passed on under"), ("other", "couldn't find this item")]
)
async def test_disposal_says_what_happened_but_never_staffs_reason(
    db_session, world, inbox, method, says
):
    item = await world.item()
    await make_claim(db_session, item, "asha@example.com")

    body = {"reason": "Torn and mouldy", "method": method}
    await world.post(f"/found-items/{item.reference_code}/dispose", body, by=world.boss)

    [(_, told)] = await inbox("asha@example.com")
    assert says in told.body and "mouldy" not in told.body


async def test_voiding_a_duplicate_moves_alerts_to_the_record_that_stays(db_session, world, inbox):
    now = datetime.now(UTC)
    item = await world.item()
    keep = await world.item(handed_in_at=now, created_at=now)
    before, after = {"created_at": now - timedelta(days=1)}, {"created_at": now}
    early = await world.report("early@example.com", item, **before)
    await world.report("late@example.com", item, **after)
    unsure = await world.report("unsure@example.com", item, **before)
    await world.match(keep, unsure, "awaiting_staff_check")
    not_hers = await world.report("not-hers@example.com", item, **before)
    await world.match(keep, not_hers, "dismissed_by_reporter")
    await make_claim(db_session, item, "claimant@example.com")

    await world.post(
        f"/found-items/{item.reference_code}/void",
        {"reason": "Logged twice", "duplicate_of": keep.reference_code},
        by=world.boss,
    )

    link = f"/items/{keep.reference_code}"
    for email in ("early@example.com", "unsure@example.com"):
        [(template, told)] = await inbox(email)
        assert (template, told.link) == ("match_found", link)
    for email in ("late@example.com", "not-hers@example.com"):
        assert templates(await inbox(email)) == ["match_closed"]
    [(template, told)] = await inbox("claimant@example.com")
    assert (template, told.link) == ("claim_update", link)
    on_survivor = select(MatchCandidate.lost_report_id, MatchCandidate.status).where(
        MatchCandidate.found_item_id == keep.id
    )
    assert dict((await db_session.execute(on_survivor)).all()) == {
        early.id: "released_to_reporter",
        unsure.id: "released_to_reporter",
        not_hers.id: "dismissed_by_reporter",
    }


async def test_a_transfer_tells_each_person_once(
    db_session,
    world,
    inbox,
    central,  # noqa: F811
):
    item = await world.item()
    ref = item.reference_code
    answered = await make_claim(db_session, item, "answered@example.com")
    await world.report("answered@example.com", item)
    await make_claim(db_session, item, "judging@example.com", recommendation=None)
    await world.report("reporter@example.com", item)
    await world.report("reporter@example.com", item)  # two reports for one item
    send = {"destination_service_counter_id": str(central.service_counter_id)}
    people = ["answered@example.com", "judging@example.com", "reporter@example.com"]

    async def told():
        return [templates(await inbox(p)) for p in people]

    await world.post(f"/found-items/{ref}/transfer", send)
    [(template, message)] = await inbox("answered@example.com")
    assert template == "item_moved" and "moving to KSG-1 counter" in message.title
    assert "gate 4" in message.body and message.link == f"/claims/{answered.id}"
    assert await told() == [[], ["item_moved"], ["item_moved"]]

    await world.post(f"/found-items/{ref}/transfer/cancel", {"shelf_location": "A1"})
    [(_, message)] = await inbox("reporter@example.com")
    assert message.title == "The item that could be yours is at RCK-1 counter"
    assert message.link == f"/items/{ref}"
    assert await told() == [["item_ready"], [], []]

    await world.post(f"/found-items/{ref}/transfer", send)
    assert await told() == [["item_moved"]] * 3  # a second move is a new message
    await world.post(f"/found-items/{ref}/receive", {"shelf_location": "B2"}, by=central)
    [(_, message)] = await inbox("answered@example.com")
    assert message.title == "The item you claimed is at KSG-1 counter"
    assert answered.claim_code not in message.body and "claim code C-" in message.body
    assert await told() == [[], [], ["item_ready"]]


async def test_an_item_found_on_its_shelf_again_is_ready(db_session, world, inbox):
    item = await world.item()
    await make_claim(db_session, item, "answered@example.com")
    await world.report("reporter@example.com", item)
    await world.post(f"/found-items/{item.reference_code}/mark-missing")
    assert await inbox("answered@example.com") == []  # the claim page says so

    await world.post(f"/found-items/{item.reference_code}/mark-found")

    assert templates(await inbox("answered@example.com")) == ["item_ready"]
    assert templates(await inbox("reporter@example.com")) == ["item_ready"]


@pytest.mark.parametrize(
    ("item_is", "says"),
    [
        ({}, "is at RCK-1 counter"),
        ({"missing_from_shelf_at": func.now()}, "locating"),
        ("in_transit", "is on its way to KSG-1 counter"),
    ],
)
async def test_judged_answers_never_hint_at_the_verdict(
    db_session,
    world,
    inbox,
    central,  # noqa: F811
    item_is,
    says,
):
    item = await world.item()
    if item_is == "in_transit":
        item_is = {
            "status": "in_transit",
            "destination_service_counter_id": central.service_counter_id,
            "transfer_sent_at": func.now(),
        }
    texts = set()
    for n, recommendation in enumerate(("likely_owner", "unlikely_owner", "manual_check")):
        email = f"{n}@example.com"
        claim = await make_claim(db_session, item, email, recommendation=None)
        if item_is:
            await db_session.execute(update(FoundItem).values(**item_is))
        assert await judging._to_staff(db_session, claim.id, True, 0.5, recommendation)
        [(_, told)] = await inbox(email)
        code = messages.show_code(claim.claim_code)
        texts.add((told.title + told.body).replace(code, "C"))
        await db_session.execute(
            update(FoundItem).values(
                status="held",
                destination_service_counter_id=None,
                transfer_sent_at=None,
                missing_from_shelf_at=None,
            )
        )
        await db_session.commit()
        await db_session.refresh(item)
    [text] = texts
    assert says in text and "owner" not in text


async def test_a_rejection_gives_the_fixed_reason_only(db_session, world, inbox):
    item = await world.item()
    claim = await make_claim(db_session, item, "asha@example.com")

    await world.post(f"/claims/{claim.id}/decision", REJECT)

    [(_, told)] = await inbox("asha@example.com")
    assert "didn't match the item" in told.body and "155370" in told.body
    assert "Card name" not in told.body


async def test_expired_claims_say_why(db_session, world, inbox):
    item = await world.item()
    await make_claim(db_session, item, "no-show@example.com")
    ravi = await factories.add(db_session, PublicAccount(email="silent@example.com"))
    await claims.start_claim(db_session, item.reference_code, ravi)
    long_ago = func.now() - timedelta(days=30)
    await db_session.execute(
        update(Claim).values(created_at=long_ago, ready_for_collection_at=long_ago)
    )

    assert await expiry.expire_claims(db_session) == 2

    [(_, told)] = await inbox("no-show@example.com")
    assert "nobody came" in told.body
    [(_, told)] = await inbox("silent@example.com")
    assert "weren't answered" in told.body


async def test_a_delayed_email_about_an_item_thats_gone_isnt_sent(
    db_session,
    world,
    mail,  # noqa: F811
):
    item = await world.item()
    report = await world.report("reporter@example.com", item)
    pair = await db_session.scalar(
        select(MatchCandidate.id).where(MatchCandidate.lost_report_id == report.id)
    )
    await messages.tell_reporter(db_session, pair)
    claim = await make_claim(db_session, item, "asha@example.com", recommendation=None)
    await judging._to_staff(db_session, claim.id, True, 1, "likely_owner")
    await world.post(f"/found-items/{item.reference_code}/mark-missing")
    await world.post(f"/found-items/{item.reference_code}/mark-found")
    await world.post(f"/claims/{claim.id}/decision", REJECT)  # all before the mail server is back
    body = {"reason": "Unclaimed", "method": "auction"}
    await world.post(f"/found-items/{item.reference_code}/dispose", body, by=world.boss)

    assert await alerts.send_due_emails(db_session) == 2

    subjects = sorted(subject for _, subject, _ in mail.sent)
    assert "wasn't approved" in subjects[0] and subjects[1].startswith("No longer available")
    in_app = select(func.count()).where(Notification.channel == "in_app")
    assert await db_session.scalar(in_app) == 6  # the history on /me stays


async def test_a_claim_asks_which_report_its_for(client, db_session, redis, world):
    item, second, third = await world.item(), await world.item(), await world.item()
    refs = [i.reference_code for i in (item, second, third)]
    other_op = await factories.add(db_session, factories.operator("Mumbai Metro"))
    await factories.add(db_session, factories.counter(other_op, "BKC-1"))
    mine = (await world.report("asha@example.com", report_code="R4MX9TP")).id
    elsewhere = await world.report("asha@example.com", transit_operator_id=other_op.id)
    closed = {"status": "withdrawn", "closed_at": func.now()}
    await world.report("asha@example.com", **closed)
    elsewhere_id, theirs = elsewhere.id, (await world.report("ravi@example.com")).id
    asha = await db_session.scalar(
        select(PublicAccount).where(PublicAccount.email == "asha@example.com")
    )
    # A match staff haven't checked may be wrong, so it doesn't answer the question.
    await world.match(item, await db_session.get_one(LostReport, mine), "awaiting_staff_check")
    await db_session.commit()
    await act_as(client, db_session, redis, asha)

    async def start(ref, **body):
        return await client.post("/claims", json={"reference_code": ref} | body)

    for body in ({}, {"lost_report_id": str(theirs)}):  # someone else's is never linked
        response = await start(refs[0], **body)
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert detail["code"] == "which_report"
        # Any network's: people mix them up.
        assert {r["id"] for r in detail["reports"]} == {str(mine), str(elsewhere_id)}
    assert await db_session.scalar(select(func.count(Claim.id))) == 0

    for ref, answer, linked in ((refs[0], str(mine), mine), (refs[1], "none", None)):
        created = await start(ref, lost_report_id=answer)
        assert created.status_code == 201
        assert await value(db_session, Claim.lost_report_id, created.json()["id"]) == linked

    await act_as(client, db_session, redis, await sign_in(client, db_session, redis, "n@x.com"))
    assert (await start(refs[2])).status_code == 201  # no reports, nothing to ask


async def test_wording_fails_loudly_for_a_status_without_one():
    with pytest.raises(ValueError, match="no wording"):
        data = {"claim_id": "1", "claim_code": "C", "summary": "Wallet", "help_contact": "1"}
        alerts.render("claim_update", data | {"status": "judging_answers"})
