import json

import pytest
from sqlalchemy import func, select

from core.crypto import decrypt
from core.db.models import AccessEvent, FoundItem, FoundItemHiddenDetail, FoundItemPhoto
from core.lostfound import intake
from tests.test_intake import GOOD
from tests.test_log_item import upload


@pytest.fixture
async def draft(client, db_session, counter_staff, photo_store, monkeypatch):
    """A draft described by a fake vision model, as the worker would leave it."""
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    fake = GenericFakeChatModel(messages=iter([AIMessage(json.dumps(GOOD))]))
    monkeypatch.setattr(intake, "get_vision_model", lambda: fake)
    code = (await upload(client)).json()["reference_code"]
    item_id = await db_session.scalar(select(FoundItem.id).where(FoundItem.reference_code == code))
    await intake.describe_found_item(db_session, item_id)
    await db_session.commit()
    return code


CONFIRM = {
    "category_slug": "bag",
    "colour": "navy blue",
    "brand": "Wildcraft",
    "public_summary": "Navy blue Wildcraft backpack",
    "found_location": "Platform 2",
    "shelf_location": "B3",
    "hidden_details": [{"detail_kind": "written_name", "value": "Priya Sharma"}],
}


async def item(db_session, code):
    return await db_session.scalar(
        select(FoundItem)
        .where(FoundItem.reference_code == code)
        .execution_options(populate_existing=True)
    )


async def test_drafts_list_shows_hidden_details_and_logs_the_view(client, db_session, draft):
    body = (await client.get("/found-items/drafts")).json()

    [listed] = body["drafts"]
    assert listed["reference_code"] == draft and listed["brand"] == "Wildcraft"
    assert {d["value"] for d in listed["hidden_details"]} == {"Priya Sharma", "a steel tiffin"}
    assert len(listed["photo_ids"]) == 1 and listed["duplicate_of"] is None
    need = {c["slug"]: c["min_details_for_likely_owner"] for c in body["categories"]}
    assert (need["wallet"], need["umbrella"]) == (2, 1)  # so the form can ask for another
    action = await db_session.scalar(select(AccessEvent.action))
    assert action == "viewed_hidden_details_for_review"


async def test_photo_route_streams_the_photo_and_logs_it(client, db_session, draft):
    [listed] = (await client.get("/found-items/drafts")).json()["drafts"]
    response = await client.get(f"/found-items/{draft}/photos/{listed['photo_ids'][0]}")

    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
    assert "private" in response.headers["cache-control"]
    actions = (await db_session.scalars(select(AccessEvent.action))).all()
    assert "viewed_photo" in actions


async def test_the_same_photo_twice_is_flagged_as_a_duplicate(client, db_session, draft):
    await upload(client, headers={"Idempotency-Key": "c" * 32})  # same image bytes, new item
    drafts = (await client.get("/found-items/drafts")).json()["drafts"]
    assert drafts[1]["duplicate_of"].startswith(f"{draft} at ")


async def test_confirm_puts_the_item_on_the_shelf(client, db_session, draft, counter_staff, queue):
    response = await client.post(f"/found-items/{draft}/confirm", json=CONFIRM)

    assert response.status_code == 204
    row = await item(db_session, draft)
    assert (row.status, row.shelf_location, row.reviewed_by_staff_id) == (
        "held",
        "B3",
        counter_staff.id,
    )
    assert row.staff_note_encrypted is None and row.latest_question_set_version == 1
    assert queue.jobs[-2:] == [
        ("index_and_match_found_item", (str(row.id),), {}),
        ("prepare_verification_questions", (str(row.id), 1), {}),
    ]
    current = (
        await db_session.scalars(
            select(FoundItemHiddenDetail).where(
                FoundItemHiddenDetail.found_item_id == row.id,
                FoundItemHiddenDetail.removed_at.is_(None),
            )
        )
    ).all()
    assert [decrypt(d.value_encrypted) for d in current] == ["Priya Sharma"]
    assert (await client.get("/search", params={"q": "wildcraft navy"})).json()[0][
        "reference_code"
    ] == draft


async def test_confirm_refuses_a_public_field_that_names_a_hidden_detail(client, db_session, draft):
    leaky = CONFIRM | {"public_summary": "Navy backpack, name tag says Priya"}
    response = await client.post(f"/found-items/{draft}/confirm", json=leaky)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        'The public summary gives away the hidden detail "Priya Sharma". Reword it, then confirm.'
    )
    assert (await item(db_session, draft)).status == "awaiting_review"


async def test_a_confirmed_item_cant_be_confirmed_or_voided_as_a_draft(client, db_session, draft):
    await client.post(f"/found-items/{draft}/confirm", json=CONFIRM)
    assert (await client.post(f"/found-items/{draft}/confirm", json=CONFIRM)).status_code == 409
    response = await client.post(f"/found-items/{draft}/void", json={"reason": "x"})
    assert response.status_code == 403  # only a supervisor voids a confirmed item


async def test_void_discards_the_draft_and_schedules_its_photos(client, db_session, draft):
    response = await client.post(f"/found-items/{draft}/void", json={"reason": "logged twice"})

    assert response.status_code == 204
    row = await item(db_session, draft)
    assert (row.status, row.status_reason) == ("voided", "logged twice")
    assert (
        await db_session.scalar(select(func.count()).where(FoundItemPhoto.delete_at.is_not(None)))
        == 1
    )
    assert (await client.get("/found-items/drafts")).json()["drafts"] == []


async def test_describe_again_requeues_the_vision_step(client, db_session, draft, queue):
    queue.jobs.clear()
    response = await client.post(f"/found-items/{draft}/describe-again")

    assert response.status_code == 204
    row = await item(db_session, draft)
    assert (row.status, row.vision_failed_attempts) == ("awaiting_description", 0)
    assert queue.jobs == [("describe_found_item", (str(row.id),), {})]
    left = await db_session.scalar(
        select(func.count()).where(
            FoundItemHiddenDetail.found_item_id == row.id,
            FoundItemHiddenDetail.removed_at.is_(None),
        )
    )
    assert left == 0


async def test_another_counters_draft_is_invisible(client, db_session, draft, redis):
    from datetime import timedelta

    from app.auth import start_session
    from tests import factories

    op = await factories.add(db_session, factories.operator("Other operator"))
    other_counter = await factories.add(db_session, factories.counter(op, "OTH-1"))
    other = await factories.add(db_session, factories.staff(op, "counter_staff", other_counter.id))
    await db_session.commit()
    client.cookies["session"] = await start_session(redis, other, timedelta(hours=1))

    assert (await client.get("/found-items/drafts")).json()["drafts"] == []
    assert (
        await client.post(f"/found-items/{draft}/void", json={"reason": "x"})
    ).status_code == 404
