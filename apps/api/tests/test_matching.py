import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import delete, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.crypto import decrypt, encrypt
from core.db.models import (
    FoundItem,
    FoundItemHiddenDetail,
    MatchCandidate,
    Notification,
    PublicAccount,
)
from core.lostfound import indexing, matching, reports, suggestions
from core.lostfound.hours import IST
from core.lostfound.intake import TryAgainLater
from core.lostfound.search import any_word
from core.notify import alerts
from tests import factories
from tests.conftest import FAKE_EMBEDDINGS

NOW = datetime.now(UTC)
TODAY = NOW.astimezone(IST).date()
HOUR = timedelta(hours=1)
MODEL = get_settings().embedding_model


class Model:
    """Gives the verdicts in order and keeps what it was sent. With none left, calls fail."""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self.answers: list[str] = []

    def bind(self, **kwargs) -> "Model":
        return self

    async def ainvoke(self, messages) -> AIMessage:
        self.sent.append(messages[-1].content)
        if not self.answers:
            raise TimeoutError
        return AIMessage(
            json.dumps({"reason": "Both have a tiffin.", "verdict": self.answers.pop(0)})
        )


@pytest.fixture
def model(monkeypatch):
    fake = Model()
    monkeypatch.setattr(indexing, "get_embeddings", lambda: FAKE_EMBEDDINGS)
    monkeypatch.setattr(matching, "get_chat_model", lambda: fake)
    return fake


@pytest.fixture
async def world(db_session):
    op = await factories.add(db_session, factories.operator())
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))
    asha = await factories.add(db_session, PublicAccount(email="asha@example.com"))

    class World:
        def __init__(self) -> None:
            self.op, self.asha = op, asha

        async def item(self, age=HOUR, hidden=(), **kwargs):
            at = NOW - age
            item = await factories.add(
                db_session,
                factories.held_item(counter, staff, handed_in_at=at, created_at=at, **kwargs),
            )
            for value in hidden:
                detail = FoundItemHiddenDetail(
                    found_item_id=item.id, detail_kind="contents", value_encrypted=encrypt(value)
                )
                await factories.add(db_session, detail)
            return item

        async def report(self, age=2 * HOUR, words="brown wallet", **kwargs):
            fields = {
                "reporter_id": self.asha.id,
                "created_at": NOW - age,
                "search_text": words,
                "lost_on": TODAY,
                "embedding": FAKE_EMBEDDINGS.embed_query(words),
                "embedding_model": MODEL,
            } | kwargs
            return await factories.add(
                db_session, factories.open_report(fields.pop("op", self.op), **fields)
            )

    return World()


async def pairs(db_session):
    rows = await db_session.scalars(
        select(MatchCandidate).execution_options(populate_existing=True)
    )
    return {row.lost_report_id: row for row in rows}


async def match_item(db_session, item):
    assert await indexing.index_found_item(db_session, item.id)
    await db_session.refresh(item)
    await matching.match_found_item(db_session, item.id)


@pytest.mark.parametrize(
    ("verdict", "status"),
    [
        ("same", "released_to_reporter"),
        ("maybe", "awaiting_staff_check"),
        ("different", "ruled_out_by_model"),
    ],
)
async def test_the_verdict_decides_what_happens_to_the_pair(
    db_session, world, model, verdict, status
):
    item, report = await world.item(), await world.report()
    model.answers = [verdict]

    await match_item(db_session, item)

    pair = (await pairs(db_session))[report.id]
    assert (pair.status, pair.model_verdict) == (status, verdict)
    assert decrypt(pair.model_reason_encrypted) == "Both have a tiffin."
    assert pair.fused_score > 0
    await db_session.refresh(item)
    assert item.matched_at is not None

    await matching.match_found_item(db_session, item.id)  # no pair is checked twice
    assert len(model.sent) == 1


async def test_hidden_details_count_only_for_reports_filed_before_the_hand_in(
    db_session, world, model
):
    item = await world.item(hidden=["steel tiffin"])
    before = await world.report(age=2 * HOUR, words="tiffin")  # only the hidden detail fits
    at_hand_in = await world.report(age=HOUR, words="tiffin")
    after = await world.report(age=HOUR / 2, words="tiffin")
    after_public = await world.report(age=HOUR / 2, words="brown wallet with a tiffin")
    model.answers = ["same", "same"]

    await match_item(db_session, item)

    found = await pairs(db_session)
    assert before.id in found and after_public.id in found
    assert at_hand_in.id not in found and after.id not in found
    with_tiffin = [text for text in model.sent if "steel tiffin" in text]
    assert len(model.sent) == 2 and len(with_tiffin) == 1
    assert "<report>tiffin</report>" in with_tiffin[0]


async def test_removed_hidden_details_are_not_used(db_session, world, model):
    item = await world.item(hidden=["steel tiffin"])
    await db_session.execute(update(FoundItemHiddenDetail).values(removed_at=NOW))
    await world.report()
    model.answers = ["same"]

    await match_item(db_session, item)

    assert len(model.sent) == 1 and "tiffin" not in model.sent[0]


async def test_an_item_is_only_compared_with_reports_it_could_answer(db_session, world, model):
    item = await world.item()
    await world.report(status="processing", expires_at=None)
    await world.report(status="withdrawn", closed_at=NOW)
    await world.report(lost_on=TODAY + timedelta(days=2))  # handed in before it was lost
    await world.report(words="purple umbrella")
    handed_in = item.handed_in_at.astimezone(IST).date()
    day_before = await world.report(lost_on=handed_in + timedelta(days=1))  # a guess, one day off
    no_date = await world.report(lost_on=None)
    model.answers = ["maybe"] * 7

    await match_item(db_session, item)

    assert set(await pairs(db_session)) == {day_before.id, no_date.id}
    assert len(model.sent) == 2  # the others cost no model call


@pytest.mark.parametrize("first", ["item", "report"])
async def test_the_wrong_network_on_a_report_still_finds_the_item(db_session, world, model, first):
    """From a real try: a bag at the railway counter, and a report that named the metro."""
    railway = await factories.add(db_session, factories.operator("Northern Railway"))
    item = await world.item()
    report = await world.report(op=railway, age=HOUR / 2 if first == "item" else 2 * HOUR)
    model.answers = ["same"]

    if first == "item":
        await matching.match_lost_report(db_session, report.id)
    else:
        await match_item(db_session, item)

    assert (await pairs(db_session))[report.id].status == "released_to_reporter"
    assert "Network that has it: Delhi Metro Rail Corporation\n" in model.sent[0]
    assert "Network on the report: Northern Railway\n" in model.sent[0]
    data = await db_session.scalar(
        select(Notification.template_data).where(Notification.channel == "email")
    )
    text = alerts.render("match_found", data).body
    assert "It's at RCK-1 counter, Delhi Metro Rail Corporation." in text


async def test_other_networks_never_push_out_the_reports_own(db_session, world, model, monkeypatch):
    monkeypatch.setattr(get_settings(), "recovery_match_check_top_n", 2)
    monkeypatch.setattr(get_settings(), "recovery_match_check_other_networks_n", 1)
    railway = await factories.add(db_session, factories.operator("Northern Railway"))
    item = await world.item()
    own = [await world.report(words="brown belt"), await world.report(words="brown bag")]
    better = [await world.report(op=railway, words="brown leather wallet") for _ in range(3)]
    model.answers = ["maybe"] * 5

    await match_item(db_session, item)

    found = set(await pairs(db_session))
    assert {r.id for r in own} < found and len(found) == 3 and found & {r.id for r in better}


async def test_a_report_sees_only_public_fields_of_items_handed_in_before_it(
    db_session, world, model
):
    lost_on = TODAY - timedelta(days=5)
    report = await world.report(age=HOUR, lost_on=lost_on)
    first_day = datetime.combine(lost_on - timedelta(days=1), datetime.min.time(), IST)
    earliest = await world.item(age=NOW - first_day, hidden=["steel tiffin"])
    await world.item(age=NOW - first_day + timedelta(minutes=1))  # too early
    await world.item(age=HOUR / 2)  # later: its own job checks it, with hidden details
    await world.item(age=2 * HOUR, missing_from_shelf_at=NOW)
    model.answers = ["same"] * 4

    await matching.match_lost_report(db_session, report.id)

    rows = (await db_session.scalars(select(MatchCandidate))).all()
    assert [row.found_item_id for row in rows] == [earliest.id]
    assert len(model.sent) == 1 and "tiffin" not in model.sent[0]
    await db_session.refresh(report)
    assert report.matched_at is not None


async def test_meaning_alone_is_enough_to_match(db_session, world, model):
    """No word in common, but the vectors agree."""
    item = await world.item(public_summary="Purse", category_slug="wallet", colour=None)
    # The item's text has a space after it because it has no hidden details to add.
    report = await world.report(
        words="batua kho gaya", embedding=FAKE_EMBEDDINGS.embed_query(f"{item.public_text} ")
    )
    model.answers = ["same"]

    await match_item(db_session, item)

    assert set(await pairs(db_session)) == {report.id}


async def test_only_the_best_candidates_reach_the_model(db_session, world, model, monkeypatch):
    monkeypatch.setattr(get_settings(), "recovery_match_check_top_n", 2)
    item = await world.item()
    weak = await world.report(words="brown belt")
    strong = [await world.report(words="brown leather wallet") for _ in range(2)]
    model.answers = ["maybe"] * 3

    await match_item(db_session, item)

    found = await pairs(db_session)
    assert set(found) == {r.id for r in strong} and weak.id not in found


async def test_a_failed_check_keeps_the_answers_and_the_third_goes_to_staff(
    db_session, world, model
):
    item = await world.item()
    first, second = await world.report(words="brown leather wallet"), await world.report()
    third = await world.report(words="brown")
    model.answers = ["same"]  # then every call fails

    with pytest.raises(TryAgainLater) as again:
        await match_item(db_session, item)
    assert again.value.seconds == 60
    assert len(model.sent) == 2  # the model is down, so the third pair isn't tried
    assert set(await pairs(db_session)) == {first.id}
    assert item.matched_at is None and item.match_failed_attempts == 1
    with pytest.raises(TryAgainLater):
        await matching.match_found_item(db_session, item.id)
    await matching.match_found_item(db_session, item.id)

    found = await pairs(db_session)
    assert found[first.id].status == "released_to_reporter"
    assert (found[second.id].status, found[second.id].model_verdict) == (
        "awaiting_staff_check",
        None,
    )
    assert found[third.id].status == "awaiting_staff_check"
    await db_session.refresh(item)
    assert item.matched_at is not None


async def test_one_unusable_answer_doesnt_stop_the_other_checks(db_session, world, model):
    item = await world.item()
    first, second = await world.report(words="brown leather wallet"), await world.report()
    model.answers = ["Not sure", "same", "Not sure", "Not sure"]

    with pytest.raises(TryAgainLater):
        await match_item(db_session, item)
    assert set(await pairs(db_session)) == {second.id}
    with pytest.raises(TryAgainLater):
        await matching.match_found_item(db_session, item.id)
    await matching.match_found_item(db_session, item.id)

    found = await pairs(db_session)
    assert found[second.id].status == "released_to_reporter"
    assert found[first.id].status == "awaiting_staff_check"


@pytest.mark.parametrize("closes", ["report", "item"])
async def test_a_pair_that_closes_while_the_model_answers_is_not_saved(
    db_session, world, model, monkeypatch, closes
):
    item, report = await world.item(), await world.report()
    ask = matching._ask_model

    async def closed_meanwhile(pair):
        if closes == "report":
            await reports.withdraw_report(db_session, report.id, reports.sent_by(world.asha))
        else:
            missing = update(FoundItem).values(missing_from_shelf_at=NOW)
            await db_session.execute(missing, execution_options={"synchronize_session": False})
        return await ask(pair)

    monkeypatch.setattr(matching, "_ask_model", closed_meanwhile)
    model.answers = ["same"]

    await match_item(db_session, item)

    assert await pairs(db_session) == {}


async def test_both_jobs_reaching_one_pair_keep_the_first_answer(db_session, world, model):
    item, report = await world.item(), await world.report()
    pair = matching._Pair(item, report, 0.03)
    row = matching._row(pair, "awaiting_staff_check", "maybe", None)
    await matching._save(db_session, [row])
    await matching._save(db_session, [row | {"status": "released_to_reporter"}])

    assert (await pairs(db_session))[report.id].status == "awaiting_staff_check"


async def test_indexing_a_report_sends_later_items_back_to_matching(db_session, world, model):
    """The item's job ran while the report was still being read, so it never saw the report."""
    report = await world.report(embedding=None, embedding_model=None)
    matched = {"matched_at": NOW, "match_failed_attempts": 3}
    later = await world.item(age=HOUR, **matched)
    earlier = await world.item(age=3 * HOUR, **matched)
    gone = await world.item(age=HOUR, missing_from_shelf_at=NOW, **matched)

    assert await indexing.index_lost_report(db_session, report.id) == [later.id]

    for row in (later, earlier, gone, report):
        await db_session.refresh(row)
    assert (later.matched_at, later.match_failed_attempts) == (None, 0)
    assert earlier.matched_at is not None and gone.matched_at is not None
    assert report.embedding is not None and report.embedding_model == MODEL
    assert await indexing.index_lost_report(db_session, report.id) == []  # only the first time


async def test_withdrawing_a_report_closes_its_open_pairs_only(db_session, world):
    report = await world.report()
    for status in ("released_to_reporter", "awaiting_staff_check", "dismissed_by_staff"):
        item = await world.item()
        pair = MatchCandidate(found_item_id=item.id, lost_report_id=report.id, status=status)
        await factories.add(db_session, pair)

    await reports.withdraw_report(db_session, report.id, reports.sent_by(world.asha))

    statuses = await db_session.scalars(select(MatchCandidate.status))
    assert sorted(statuses) == ["closed_report_ended", "closed_report_ended", "dismissed_by_staff"]


async def test_the_sweeper_requeues_unmatched_reports(db_session, world):
    old = NOW - HOUR
    waiting = await world.report(updated_at=old)
    old_model = await world.report(updated_at=old, matched_at=old, embedding_model="old")
    await world.report(updated_at=old, matched_at=old)
    await world.report(updated_at=NOW)

    assert sorted(await indexing.stale_jobs(db_session, NOW)) == sorted(
        ("index_and_match_lost_report", (str(r.id),)) for r in (waiting, old_model)
    )


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("The bag with a red zip", "'bag' | 'red' | 'zip'"),
        ("काला बैग; it's O'Brien's & 'x", None),
        ("the with a", ""),
        ("", ""),
    ],
)
async def test_any_word_drops_filler_and_survives_odd_text(db_session, description, expected):
    query = await db_session.scalar(select(await any_word(db_session, description)))
    if expected is None:
        assert "काला" in query
    else:
        assert sorted(query.split(" | ")) == sorted(expected.split(" | "))


@pytest.fixture
async def committed(db_engine):
    """An item, a report and its reporter saved for real, so two connections can race."""
    async with AsyncSession(db_engine, expire_on_commit=False) as setup:
        op = await factories.add(setup, factories.operator("Race Metro"))
        counter = await factories.add(setup, factories.counter(op, "RACE-1"))
        staff = await factories.add(setup, factories.staff(op, "counter_staff", counter.id))
        account = await factories.add(setup, PublicAccount(email="race@example.com"))
        item = await factories.add(setup, factories.held_item(counter, staff))
        report = await factories.add(setup, factories.open_report(op, reporter_id=account.id))
        await setup.commit()
    yield item, report, account, staff
    async with AsyncSession(db_engine) as cleanup:
        await cleanup.execute(delete(Notification))
        await cleanup.execute(delete(MatchCandidate))
        for created in (report, item, account, staff, counter, op):
            table = type(created)
            await cleanup.execute(delete(table).where(table.id == created.id))
        await cleanup.commit()


async def test_a_report_withdrawn_during_the_save_keeps_no_open_pair(db_engine, committed):
    """Withdrawing waits for the save, then closes the pair."""
    item, report, account, _ = committed
    row = matching._row(matching._Pair(item, report, 0.03), "released_to_reporter", "same", None)

    async def save():
        async with AsyncSession(db_engine) as session:
            await matching._save(session, [row])
            await asyncio.sleep(0.3)
            await session.commit()

    async def withdraw():
        await asyncio.sleep(0.1)
        async with AsyncSession(db_engine) as session:
            await reports.withdraw_report(session, report.id, reports.sent_by(account))
            await session.commit()

    await asyncio.gather(save(), withdraw())
    async with AsyncSession(db_engine) as session:
        assert await session.scalar(select(MatchCandidate.status)) == "closed_report_ended"


async def test_a_pair_that_closes_while_staff_confirm_sends_no_alert(db_engine, committed):
    item, report, account, staff = committed
    async with AsyncSession(db_engine) as session:
        pair = MatchCandidate(
            found_item_id=item.id, lost_report_id=report.id, status="awaiting_staff_check"
        )
        pair_id = (await factories.add(session, pair)).id
        await session.commit()

    async def withdraw():
        async with AsyncSession(db_engine) as session:
            await reports.withdraw_report(session, report.id, reports.sent_by(account))
            await asyncio.sleep(0.3)
            await session.commit()

    async def confirm():
        await asyncio.sleep(0.1)
        async with AsyncSession(db_engine) as session:
            with pytest.raises(LookupError):
                await suggestions.decide(session, pair_id, true(), staff, is_match=True)

    await asyncio.gather(withdraw(), confirm())
    async with AsyncSession(db_engine) as session:
        assert await session.scalar(select(MatchCandidate.status)) == "closed_report_ended"
        assert await session.scalar(select(Notification.id)) is None
