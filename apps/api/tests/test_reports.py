from types import SimpleNamespace

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from core.db.models import AssistantConversation, LostReport, MatchCandidate, PublicAccount
from tests.factories import add, counter, draft_item, open_report, operator, staff


@pytest.fixture
async def world(db_session):
    op = await add(db_session, operator())
    rck = await add(db_session, counter(op, "RCK-1"))
    return SimpleNamespace(
        op=op,
        rck=rck,
        rajiv=await add(db_session, staff(op, "counter_staff", rck.id)),
        asha=await add(db_session, PublicAccount(email="asha@example.com")),
    )


async def test_valid_reports(db_session, world):
    await add(db_session, open_report(world.op, reporter_id=world.asha.id))
    # A walk-in's report filed by staff, before anyone added an email.
    await add(db_session, open_report(world.op, filed_by_staff_id=world.rajiv.id))
    await add(
        db_session,
        open_report(world.op, reporter_id=world.asha.id, status="processing", expires_at=None),
    )
    await add(
        db_session,
        open_report(world.op, reporter_id=world.asha.id, status="withdrawn", closed_at=func.now()),
    )


# Each case starts from a valid open report by Asha and breaks exactly one rule.
BROKEN_REPORTS = [
    (lambda w: {"reporter_id": None}, "has_reporter_or_staff"),
    (lambda w: {"expires_at": None}, "open_has_expiry"),
    (lambda w: {"status": "withdrawn"}, "closed_at_when_final"),
    (lambda w: {"closed_at": func.now()}, "closed_at_when_final"),
    (lambda w: {"status": "lost"}, "status"),
    (lambda w: {"category_slug": "sofa"}, "category_slug"),
]


@pytest.mark.parametrize(("overrides", "constraint"), BROKEN_REPORTS)
async def test_broken_reports_are_refused(db_session, world, overrides, constraint):
    with pytest.raises(IntegrityError, match=f"ck_lost_reports_{constraint}"):
        await add(
            db_session, open_report(world.op, **{"reporter_id": world.asha.id} | overrides(world))
        )


async def test_search_text_is_searchable(db_session, world):
    report = await add(
        db_session,
        open_report(
            world.op, reporter_id=world.asha.id, search_text="black backpack with a laptop inside"
        ),
    )
    query = select(LostReport.id).where(
        LostReport.search_text_tsv.op("@@")(func.plainto_tsquery("simple", "Black backpack"))
    )
    assert await db_session.scalar(query) == report.id


async def test_a_conversation_belongs_to_an_account_or_a_device(db_session, world):
    await add(db_session, AssistantConversation(anonymous_device_id="device-123"))
    await add(db_session, AssistantConversation(public_account_id=world.asha.id))
    with pytest.raises(IntegrityError, match="ck_assistant_conversations_has_account_or_device"):
        await add(db_session, AssistantConversation())


def candidate(item, report, **kwargs) -> MatchCandidate:
    fields = {
        "found_item_id": item.id,
        "lost_report_id": report.id,
        "fused_score": 0.03,
        "model_verdict": "maybe",
        "status": "awaiting_staff_check",
    } | kwargs
    return MatchCandidate(**fields)


async def test_one_match_candidate_per_pair(db_session, world):
    item = await add(db_session, draft_item(world.rck))
    report = await add(db_session, open_report(world.op, reporter_id=world.asha.id))
    await add(db_session, candidate(item, report))
    with pytest.raises(IntegrityError, match="uq_match_candidates_found_item_id_lost_report_id"):
        await add(db_session, candidate(item, report, model_verdict="same"))


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [({"model_verdict": "probably"}, "model_verdict"), ({"status": "matched"}, "status")],
)
async def test_unknown_match_values_are_refused(db_session, world, overrides, constraint):
    item = await add(db_session, draft_item(world.rck))
    report = await add(db_session, open_report(world.op, reporter_id=world.asha.id))
    with pytest.raises(IntegrityError, match=f"ck_match_candidates_{constraint}"):
        await add(db_session, candidate(item, report, **overrides))
