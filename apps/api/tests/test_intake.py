import json
from datetime import UTC, datetime

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from sqlalchemy import select

from core.crypto import decrypt
from core.db.models import FoundItem, FoundItemHiddenDetail
from core.lostfound import custody, intake
from core.lostfound.photos import save_photo

GOOD = {
    "category_slug": "bag",
    "colour": "navy blue",
    "brand": "Wildcraft",
    "public_summary": "Navy blue Wildcraft backpack with a front pocket",
    "found_location": "Platform 2",
    "hidden_details": [
        {"detail_kind": "written_name", "value": "Priya Sharma"},
        {"detail_kind": "contents", "value": "a steel tiffin"},
    ],
    "category_confidence": 0.95,
    "colour_confidence": 0.7,
}


@pytest.fixture
def model(monkeypatch):
    """Replies with the given answers in order, and records what it was sent."""

    def use(*answers):
        calls = []
        fake = GenericFakeChatModel(messages=iter(AIMessage(a) for a in answers))
        original = fake.ainvoke

        async def recording(messages, *args, **kwargs):
            calls.append(messages)
            return await original(messages, *args, **kwargs)

        object.__setattr__(fake, "ainvoke", recording)
        monkeypatch.setattr(intake, "get_vision_model", lambda: fake)
        return calls

    return use


@pytest.fixture
async def item(db_session, photo_store, counter_staff):
    key = await save_photo(b"jpeg bytes")
    logged = await custody.log_found_item(
        db_session, counter_staff, [(key, "sha")], "found on platform 2", datetime.now(UTC)
    )
    return logged.id


async def details(db_session, item_id):
    rows = await db_session.scalars(
        select(FoundItemHiddenDetail).where(FoundItemHiddenDetail.found_item_id == item_id)
    )
    return {(d.detail_kind, decrypt(d.value_encrypted)) for d in rows}


async def test_a_good_answer_becomes_a_draft(db_session, item, model):
    calls = model(json.dumps(GOOD))

    await intake.describe_found_item(db_session, item)

    row = await db_session.get(FoundItem, item, populate_existing=True)
    assert (row.status, row.category_slug, row.brand) == ("awaiting_review", "bag", "Wildcraft")
    assert row.vision_confidence == {"category": 0.95, "colour": 0.7}
    assert not row.has_redaction_warning
    assert await details(db_session, item) == {
        ("written_name", "Priya Sharma"),
        ("contents", "a steel tiffin"),
    }
    sent = calls[0][1].content
    assert "found on platform 2" in sent[0]["text"]
    assert sent[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


async def test_a_leaked_hidden_detail_is_removed_from_public_fields(db_session, item, model):
    leaky = GOOD | {"public_summary": "Navy blue bag, Priya Sharma written inside"}
    model(json.dumps(leaky))

    await intake.describe_found_item(db_session, item)

    row = await db_session.get(FoundItem, item, populate_existing=True)
    assert row.public_summary == "Navy blue Wildcraft bag"
    assert row.has_redaction_warning


async def test_id_numbers_keep_only_the_last_4_digits(db_session, item, model):
    card = GOOD | {
        "hidden_details": [{"detail_kind": "id_number_last4", "value": "1234 5678 9012"}]
    }
    model(json.dumps(card))
    await intake.describe_found_item(db_session, item)
    assert await details(db_session, item) == {("id_number_last4", "9012")}


async def test_an_invalid_answer_gets_one_retry_with_the_error(db_session, item, model):
    calls = model(json.dumps(GOOD | {"category_slug": "spaceship"}), json.dumps(GOOD))

    await intake.describe_found_item(db_session, item)

    assert len(calls) == 2 and "Invalid answer" in calls[1][-1].content
    assert "spaceship" not in calls[1][-1].content  # the error, not the input, goes back
    row = await db_session.get(FoundItem, item, populate_existing=True)
    assert row.status == "awaiting_review"


async def test_failures_retry_then_leave_an_empty_draft(db_session, item, model):
    for attempt in (1, 2):
        model("not json", "still not json")
        with pytest.raises(intake.TryAgainLater) as retry:
            await intake.describe_found_item(db_session, item)
        assert retry.value.seconds == 60 * attempt

    model("not json", "still not json")
    await intake.describe_found_item(db_session, item)

    row = await db_session.get(FoundItem, item, populate_existing=True)
    assert (row.status, row.vision_failed_attempts, row.public_summary) == (
        "awaiting_review",
        3,
        None,
    )


async def test_a_second_run_changes_nothing(db_session, item, model):
    model(json.dumps(GOOD))
    await intake.describe_found_item(db_session, item)
    calls = model(json.dumps(GOOD | {"brand": "Skybags"}))

    await intake.describe_found_item(db_session, item)

    assert calls == []
    row = await db_session.get(FoundItem, item, populate_existing=True)
    assert row.brand == "Wildcraft"
    assert len(await details(db_session, item)) == 2


async def test_a_photo_the_worker_cant_read_counts_as_a_failed_attempt(
    db_session, item, model, photo_store
):
    for photo in photo_store.iterdir():
        photo.unlink()
    calls = model(json.dumps(GOOD))

    with pytest.raises(intake.TryAgainLater):
        await intake.describe_found_item(db_session, item)

    assert calls == []
    row = await db_session.get(FoundItem, item, populate_existing=True)
    assert (row.status, row.vision_failed_attempts) == ("awaiting_description", 1)
