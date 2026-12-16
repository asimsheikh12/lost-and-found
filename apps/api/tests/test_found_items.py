import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from core.db.models import (
    FoundItem,
    FoundItemCustodyEvent,
    FoundItemHiddenDetail,
    FoundItemVerificationQuestion,
    found_item_reference_seq,
)
from tests.factories import add, counter, draft_item, held_item, operator, staff


@pytest.fixture
async def world(db_session):
    op = await add(db_session, operator())
    rck = await add(db_session, counter(op, "RCK-1"))
    kg = await add(db_session, counter(op, "KG-1"))
    rajiv = await add(db_session, staff(op, "counter_staff", rck.id))
    return SimpleNamespace(rck=rck, kg=kg, rajiv=rajiv, item_id=uuid.uuid4())


async def test_public_text_is_generated_and_searchable(db_session, world):
    item = await add(
        db_session, held_item(world.rck, world.rajiv, category_slug="id_document", brand=None)
    )
    await db_session.refresh(item)
    assert item.public_text == "id document brown  Platform 2 bench Brown leather wallet"

    query = select(FoundItem.id).where(
        FoundItem.public_text_tsv.op("@@")(func.plainto_tsquery("simple", "ID document"))
    )
    assert await db_session.scalar(query) == item.id


async def test_valid_items_in_every_shape(db_session, world):
    await add(db_session, draft_item(world.rck))
    await add(
        db_session,
        held_item(
            world.rck,
            world.rajiv,
            status="in_transit",
            destination_service_counter_id=world.kg.id,
            transfer_sent_at=func.now(),
        ),
    )
    await add(db_session, draft_item(world.rck, status="voided", status_reason="Logged twice"))
    await add(
        db_session,
        held_item(
            world.rck,
            world.rajiv,
            status="disposed",
            status_reason="Unclaimed for a year",
            disposal_method="donation",
        ),
    )


async def test_handed_in_at_cannot_differ_from_created_at(db_session, world):
    item = await add(db_session, draft_item(world.rck))
    await db_session.refresh(item)
    assert item.handed_in_at == item.created_at

    with pytest.raises(IntegrityError, match="ck_found_items_handed_in_at_is_created_at"):
        await add(db_session, draft_item(world.rck, handed_in_at=datetime(2026, 1, 1)))


# Each case starts from a valid draft or held item and breaks exactly one rule.
BROKEN_ITEMS = [
    ("held", lambda w: {"category_slug": "sofa"}, "category_slug"),
    ("held", lambda w: {"status": "lost"}, "status"),
    ("draft", lambda w: {"status": "held"}, "confirmed_item_is_complete"),
    ("held", lambda w: {"status": "in_transit"}, "destination_only_in_transit"),
    (
        "held",
        lambda w: {"status": "in_transit", "destination_service_counter_id": w.kg.id},
        "transfer_sent_at_with_destination",
    ),
    (
        "held",
        lambda w: {
            "status": "in_transit",
            "destination_service_counter_id": w.rck.id,
            "transfer_sent_at": func.now(),
        },
        "destination_is_another_counter",
    ),
    ("draft", lambda w: {"status": "voided"}, "status_reason_when_closed"),
    ("held", lambda w: {"status_reason": "Looks damaged"}, "status_reason_when_closed"),
    (
        "held",
        lambda w: {"status": "disposed", "status_reason": "Old"},
        "disposal_method_when_disposed",
    ),
    (
        "held",
        lambda w: {"status": "voided", "status_reason": "Same wallet as LF-2026-00398"},
        "confirmed_void_names_survivor",
    ),
    (
        "held",
        lambda w: {"id": w.item_id, "duplicate_of_found_item_id": w.item_id},
        "not_a_duplicate_of_itself",
    ),
    (
        "held",
        lambda w: {"status": "returned_to_owner", "missing_from_shelf_at": func.now()},
        "missing_only_on_shelf",
    ),
]


@pytest.mark.parametrize(("base", "overrides", "constraint"), BROKEN_ITEMS)
async def test_broken_items_are_refused(db_session, world, base, overrides, constraint):
    if base == "draft":
        item = draft_item(world.rck, **overrides(world))
    else:
        item = held_item(world.rck, world.rajiv, **overrides(world))
    with pytest.raises(IntegrityError, match=f"ck_found_items_{constraint}"):
        await add(db_session, item)


async def details_and_items(db_session, world):
    item = await add(db_session, draft_item(world.rck))
    other = await add(db_session, draft_item(world.rck))
    detail = await add(
        db_session, FoundItemHiddenDetail(found_item_id=item.id, detail_kind="marks")
    )
    return item, other, detail


def question(item, detail, position: int) -> FoundItemVerificationQuestion:
    return FoundItemVerificationQuestion(
        found_item_id=item.id,
        question_set_version=1,
        hidden_detail_id=detail.id,
        question_text="Describe any marks on it.",
        source="template",
        position=position,
    )


async def test_a_question_tests_a_detail_of_its_own_item(db_session, world):
    item, other, detail = await details_and_items(db_session, world)
    await add(db_session, question(item, detail, 1))
    with pytest.raises(IntegrityError, match="fk_found_item_verification_questions_hidden_detail"):
        await add(db_session, question(other, detail, 1))


async def test_a_question_set_has_one_question_per_position(db_session, world):
    item, _, detail = await details_and_items(db_session, world)
    second = await add(
        db_session, FoundItemHiddenDetail(found_item_id=item.id, detail_kind="other")
    )
    await add(db_session, question(item, detail, 1))
    with pytest.raises(IntegrityError, match="uq_found_item_verification_questions_position"):
        await add(db_session, question(item, second, 1))


async def test_unknown_detail_kind_is_refused(db_session, world):
    item = await add(db_session, draft_item(world.rck))
    with pytest.raises(IntegrityError, match="ck_found_item_hidden_details_detail_kind"):
        await add(db_session, FoundItemHiddenDetail(found_item_id=item.id, detail_kind="pin"))


async def test_only_the_daily_job_records_events_without_staff(db_session, world):
    item = await add(db_session, draft_item(world.rck))
    await add(
        db_session, FoundItemCustodyEvent(found_item_id=item.id, event_type="marked_unclaimed")
    )
    with pytest.raises(IntegrityError, match="ck_found_item_custody_events_recorded_by_staff"):
        await add(db_session, FoundItemCustodyEvent(found_item_id=item.id, event_type="handed_in"))


async def test_reference_numbers_come_from_the_sequence(db_session):
    first = await db_session.scalar(found_item_reference_seq.next_value())
    assert await db_session.scalar(found_item_reference_seq.next_value()) == first + 1


async def test_custody_events_cannot_be_changed_or_removed(db_session, world):
    item = await add(db_session, draft_item(world.rck))
    event = await add(
        db_session,
        FoundItemCustodyEvent(
            found_item_id=item.id, event_type="handed_in", recorded_by_staff_id=world.rajiv.id
        ),
    )
    for statement in (
        update(FoundItemCustodyEvent).values(event_type="voided"),
        delete(FoundItemCustodyEvent),
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            async with db_session.begin_nested():  # the refusal rolls back only this savepoint
                await db_session.execute(statement.where(FoundItemCustodyEvent.id == event.id))
