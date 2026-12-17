import json
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from sqlalchemy import select

from core.config import get_settings
from core.crypto import encrypt
from core.db.models import (
    FoundItemHiddenDetail,
    FoundItemVerificationQuestion,
    ServiceCounter,
    StaffAccount,
)
from core.lostfound import custody, indexing, questions
from core.lostfound.categories import CATEGORIES
from tests import factories

TEMPLATES = CATEGORIES["bag"].question_templates


@pytest.fixture
def model(monkeypatch):
    def use(*answers):
        fake = GenericFakeChatModel(messages=iter(AIMessage(a) for a in answers))
        monkeypatch.setattr(questions, "get_chat_model", lambda: fake)

    return use


async def make_item(db_session, details, **kwargs):
    op = await factories.add(db_session, factories.operator())
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))
    fields = {"category_slug": "bag", "current_question_set_version": None} | kwargs
    item = await factories.add(db_session, factories.held_item(counter, staff, **fields))
    for kind, value in details:
        await factories.add(
            db_session,
            FoundItemHiddenDetail(
                found_item_id=item.id, detail_kind=kind, value_encrypted=encrypt(value)
            ),
        )
    return item


async def stored(db_session, item):
    rows = await db_session.scalars(
        select(FoundItemVerificationQuestion)
        .where(FoundItemVerificationQuestion.found_item_id == item.id)
        .order_by(FoundItemVerificationQuestion.position)
    )
    return [(q.question_text, q.source) for q in rows]


DETAILS = [
    ("marks", "tiger sticker"),
    ("contents", "a steel tiffin"),
    ("written_name", "Priya Sharma"),
]


async def test_leaky_questions_get_the_template(db_session, model):
    item = await make_item(db_session, DETAILS)
    # Asked most specific first: the name, then the contents, then the marks.
    model(
        json.dumps(
            {
                "questions": [
                    "Is the name Priya Sharma?",  # caught by the code check
                    "What food container is inside?",  # caught by the model check below
                    "Describe any sticker on it.",
                ]
            }
        ),
        json.dumps({"reveals": [False, True, False]}),
    )

    assert await questions.prepare_verification_questions(db_session, item.id, 1)

    assert await stored(db_session, item) == [
        (TEMPLATES["written_name"], "template"),
        (TEMPLATES["contents"], "template"),
        ("Describe any sticker on it.", "generated"),
    ]
    await db_session.refresh(item)
    assert item.current_question_set_version == 1


async def test_a_bad_model_answer_means_templates_for_all(db_session, model):
    item = await make_item(db_session, DETAILS[:2])
    model("not json")

    assert await questions.prepare_verification_questions(db_session, item.id, 1)

    assert await stored(db_session, item) == [
        (TEMPLATES["contents"], "template"),
        (TEMPLATES["marks"], "template"),
    ]


async def test_no_hidden_details_publishes_an_empty_set(db_session, model):
    item = await make_item(db_session, [])

    assert await questions.prepare_verification_questions(db_session, item.id, 1)

    await db_session.refresh(item)
    assert item.current_question_set_version == 1 and await stored(db_session, item) == []


async def test_an_old_version_is_never_used(db_session, model):
    item = await make_item(db_session, DETAILS, latest_question_set_version=2)
    model("not json")

    assert not await questions.prepare_verification_questions(db_session, item.id, 1)
    assert not await custody.publish_question_set(db_session, item.id, 1, [])  # its own check

    await db_session.refresh(item)
    assert item.current_question_set_version is None and await stored(db_session, item) == []


async def test_a_second_run_stores_nothing_new(db_session):
    item = await make_item(db_session, DETAILS[:1])
    detail_id = await db_session.scalar(
        select(FoundItemHiddenDetail.id).where(FoundItemHiddenDetail.found_item_id == item.id)
    )
    rows = [(detail_id, "Describe any marks.", "template")]

    assert await custody.publish_question_set(db_session, item.id, 1, rows)
    assert await custody.publish_question_set(db_session, item.id, 1, rows)

    assert await stored(db_session, item) == [("Describe any marks.", "template")]


def test_at_most_4_details_get_questions_most_specific_first():
    kinds = ["other", "marks", "serial_number", "contents", "written_name"]
    chosen = questions.most_specific(FoundItemHiddenDetail(detail_kind=k) for k in kinds)
    assert [d.detail_kind for d in chosen] == ["serial_number", "written_name", "contents", "marks"]


async def test_sweeper_requeues_items_whose_questions_never_arrived(db_session):
    now = datetime.now(UTC)
    old = now - timedelta(minutes=get_settings().recovery_sweeper_stale_minutes + 1)
    item = await make_item(
        db_session,
        [],
        updated_at=old,
        latest_question_set_version=3,
        public_embedding=[0.1] * 384,
        embedding_model=get_settings().embedding_model,
        matched_at=old,
    )

    ready = factories.held_item(
        await db_session.get(ServiceCounter, item.current_service_counter_id),
        await db_session.get(StaffAccount, item.reviewed_by_staff_id),
        updated_at=old,
        public_embedding=[0.1] * 384,
        embedding_model=get_settings().embedding_model,
        matched_at=old,
    )
    await factories.add(db_session, ready)  # has its questions, so it's left alone

    assert await indexing.stale_jobs(db_session, now) == [
        ("prepare_verification_questions", (str(item.id), 3))
    ]
