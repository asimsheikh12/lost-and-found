import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.db.models import LostReport, PublicAccount, TransitOperator
from core.lostfound import indexing, reports
from core.lostfound.hours import IST
from core.lostfound.intake import TryAgainLater
from tests import factories
from tests.test_claim_flow import sign_in

TODAY = datetime.now(IST).date()
FOUND = {
    "english_text": "Black backpack with a laptop inside",
    "category_slug": "bag",
    "colour": "black",
    "brand": None,
    "specific_details": {"contents": "a laptop", "id_number_last4": "1234 5678 9012"},
}


@pytest.fixture
async def op(db_session):
    return await factories.add(db_session, factories.operator())


@pytest.fixture
async def asha(client, db_session, redis, op):
    return await sign_in(client, db_session, redis, "asha@example.com")


@pytest.fixture
def model(monkeypatch):
    """The model gives these answers in order; with none left, the call fails."""

    def use(*answers):
        fake = GenericFakeChatModel(messages=iter(AIMessage(a) for a in answers))
        monkeypatch.setattr(reports, "get_chat_model", lambda: fake)

    return use


def body(op, **changes):
    return {
        "transit_operator_id": str(op.id),
        "text": "kala bag, andar laptop tha",
        "lost_on": str(TODAY),
        "lost_location": "Rajiv Chowk",
    } | changes


async def add_reports(db_session, op, account, *statuses, days_ago=0):
    for status in statuses:
        final = status in ("withdrawn", "expired", "resolved")
        await factories.add(
            db_session,
            factories.open_report(
                op,
                reporter_id=account.id,
                status=status,
                closed_at=func.now() if final else None,
                created_at=func.now() - timedelta(days=days_ago),
            ),
        )
    await db_session.commit()


async def test_a_passenger_files_a_report_and_sees_it_on_me(client, db_session, queue, op, asha):
    response = await client.post("/lost-reports", json=body(op))

    assert response.status_code == 201
    code = response.json()["report_code"]
    assert code.startswith("R-") and len(code) == 9
    report = await db_session.scalar(select(LostReport))
    assert queue.jobs == [("extract_lost_report", (str(report.id),), {})]
    [mine] = (await client.get("/lost-reports/mine")).json()
    assert mine["report_code"] == code and mine["status"] == "processing"
    assert mine["text"] == "kala bag, andar laptop tha"  # their own words, unchanged
    assert mine["operator_name"] == op.name


async def test_filing_needs_a_passenger_session(client, op):
    assert (await client.post("/lost-reports", json=body(op))).status_code == 401


@pytest.mark.parametrize(
    "change", [{"text": "  bag     "}, {"lost_on": str(TODAY + timedelta(days=1))}]
)
async def test_bad_reports_are_refused(client, op, asha, change):
    assert (await client.post("/lost-reports", json=body(op, **change))).status_code == 422


async def test_an_unknown_network_is_refused(client, op, asha):
    unknown = body(op, transit_operator_id=str(asha.id))
    assert (await client.post("/lost-reports", json=unknown)).status_code == 404


async def test_three_active_reports_are_the_limit_until_one_is_withdrawn(
    client, db_session, op, asha
):
    await add_reports(db_session, op, asha, "processing", "open", "open")
    report = body(op)  # read now: a refused request rolls back and expires loaded rows

    refused = await client.post("/lost-reports", json=report)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "open_report_limit"

    mine = (await client.get("/lost-reports/mine")).json()
    withdraw = f"/lost-reports/{mine[0]['id']}/withdraw"
    assert (await client.post(withdraw)).status_code == 204
    assert (await client.post(withdraw)).status_code == 404  # already closed
    assert (await client.post("/lost-reports", json=report)).status_code == 201


async def test_five_reports_in_7_days_are_the_limit_even_when_withdrawn(
    client, db_session, op, asha
):
    await add_reports(db_session, op, asha, *["withdrawn"] * 3, days_ago=8)  # too old to count
    await add_reports(db_session, op, asha, "withdrawn", days_ago=5)
    await add_reports(db_session, op, asha, *["expired"] * 3)
    assert (await client.post("/lost-reports", json=body(op))).status_code == 201  # the fifth

    refused = (await client.post("/lost-reports", json=body(op))).json()["detail"]

    assert refused["code"] == "new_report_limit"
    reopens = datetime.now(IST) + timedelta(days=2)  # when the one from 5 days ago ages out
    assert f"after {reopens:%-d %B}" in refused["message"]
    assert datetime.fromisoformat(refused["try_again_at"]).date() == reopens.date()


async def test_nobody_else_can_withdraw_a_report(client, db_session, redis, op, asha):
    await add_reports(db_session, op, asha, "open")
    report_id = await db_session.scalar(select(LostReport.id))
    await sign_in(client, db_session, redis, "ravi@example.com")

    assert (await client.post(f"/lost-reports/{report_id}/withdraw")).status_code == 404
    assert (await client.get("/lost-reports/mine")).json() == []


async def filed(db_session, op):
    account = await factories.add(db_session, PublicAccount(email="asha@example.com"))
    report = await reports.file_report(
        db_session,
        account,
        transit_operator_id=op.id,
        text="kala bag, andar laptop tha",
        lost_on=TODAY,
        lost_location="Rajiv Chowk",
    )
    return account, report


async def test_reading_a_report_fills_its_fields_and_opens_it(db_session, op, model):
    _, report = await filed(db_session, op)
    model(json.dumps(FOUND))

    await reports.extract_lost_report(db_session, report.id)

    await db_session.refresh(report)
    assert report.status == "open" and report.category_slug == "bag"
    assert report.specific_details == {"contents": "a laptop", "id_number_last4": "9012"}
    assert report.search_text == (
        "bag black Rajiv Chowk Black backpack with a laptop inside a laptop 9012"
    )
    await db_session.refresh(op)
    days = timedelta(days=op.lost_report_expires_after_days)
    assert report.expires_at == await db_session.scalar(select(func.now())) + days


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        (
            {
                "contents": "a laptop",
                "marks": None,
                "material": "leather",
                "other": "",
                "written_name": ["A"],
            },
            "contents",
        ),
        (None, None),
    ],
)
async def test_unusable_details_dont_lose_the_rest_of_the_answer(
    db_session, op, model, given, kept
):
    _, report = await filed(db_session, op)
    model(json.dumps(FOUND | {"specific_details": given}))

    await reports.extract_lost_report(db_session, report.id)

    await db_session.refresh(report)
    assert report.status == "open" and report.colour == "black"
    assert report.specific_details == ({kept: "a laptop"} if kept else None)


async def test_after_3_failures_the_report_opens_with_the_passengers_words(db_session, op, model):
    _, report = await filed(db_session, op)
    model("not json", "{}")  # two invalid answers, then the call itself fails

    for _ in range(2):
        with pytest.raises(TryAgainLater):
            await reports.extract_lost_report(db_session, report.id)
        await db_session.refresh(report)
        assert report.status == "processing"
    await reports.extract_lost_report(db_session, report.id)

    await db_session.refresh(report)
    assert report.status == "open" and report.english_text is None
    assert report.search_text == "kala bag, andar laptop tha Rajiv Chowk"


async def test_a_report_withdrawn_while_being_read_stays_withdrawn(
    db_session, op, model, monkeypatch
):
    account, report = await filed(db_session, op)

    async def withdrawn_meanwhile(text):
        await reports.withdraw_report(db_session, report.id, reports.sent_by(account))
        return reports._Extracted.model_validate(FOUND)

    monkeypatch.setattr(reports, "_ask_model", withdrawn_meanwhile)
    await reports.extract_lost_report(db_session, report.id)

    await db_session.refresh(report)
    assert report.status == "withdrawn"


async def test_the_sweeper_requeues_reports_stuck_in_processing(db_session, op):
    _, report = await filed(db_session, op)
    now = datetime.now(UTC)
    assert await indexing.stale_jobs(db_session, now) == []
    await db_session.execute(update(LostReport).values(updated_at=now - timedelta(hours=1)))
    assert await indexing.stale_jobs(db_session, now) == [
        ("extract_lost_report", (str(report.id),))
    ]


async def test_two_reports_sent_at_once_cannot_pass_the_limit(db_engine):
    """Real commits on two connections, so the account lock is what's tested."""
    async with AsyncSession(db_engine, expire_on_commit=False) as setup:
        op = await factories.add(setup, factories.operator("Race Metro"))
        account = await factories.add(setup, PublicAccount(email="race@example.com"))
        await add_reports(setup, op, account, "open", "open")

    async def send():
        async with AsyncSession(db_engine) as session:
            try:
                await reports.file_report(
                    session,
                    account,
                    transit_operator_id=op.id,
                    text="black bag",
                    lost_on=TODAY,
                    lost_location=None,
                )
                await asyncio.sleep(0.2)  # hold the transaction open while the other one runs
                await session.commit()
                return "sent"
            except reports.ReportRefused as e:
                return e.code

    try:
        assert sorted(await asyncio.gather(send(), send())) == ["open_report_limit", "sent"]
    finally:
        async with AsyncSession(db_engine) as cleanup:
            await cleanup.execute(delete(LostReport).where(LostReport.transit_operator_id == op.id))
            await cleanup.execute(delete(PublicAccount).where(PublicAccount.id == account.id))
            await cleanup.execute(delete(TransitOperator).where(TransitOperator.id == op.id))
            await cleanup.commit()
