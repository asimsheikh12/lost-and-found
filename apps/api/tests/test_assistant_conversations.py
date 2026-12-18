import asyncio
import json
import uuid
from datetime import timedelta
from typing import cast

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant import own_conversation, start_conversation
from core.config import get_settings
from core.db.models import AssistantConversation, LostReport
from core.lostfound import assistant
from tests.test_assistant import Script, save, use
from tests.test_claim_flow import sign_in
from tests.test_search import PUBLIC_FIELDS
from tests.test_search import setup as make_items


async def start(client):
    return await client.post("/assistant/conversations")


async def can_open(db_session, chat_id, account=None, device_id=None):
    try:
        return (await own_conversation(chat_id, account, db_session, device_id)).id == chat_id
    except HTTPException as e:
        assert e.status_code == 404
        return False


async def test_an_anonymous_chat_opens_only_in_the_browser_that_started_it(client, db_session):
    response = await start(client)
    assert response.status_code == 201
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie
    chat_id, device = uuid.UUID(response.json()["id"]), client.cookies["device_id"]

    assert await can_open(db_session, chat_id, device_id=device)
    assert not await can_open(db_session, chat_id, device_id="another browser")
    assert not await can_open(db_session, chat_id)
    chat = await db_session.get_one(AssistantConversation, chat_id)
    assert chat.anonymous_device_id != device  # only its hash is stored

    assert "set-cookie" not in (await start(client)).headers  # the browser keeps its id


async def test_an_accounts_chat_needs_that_account(client, db_session, redis):
    await start(client)  # so this browser has a device id too
    device = client.cookies["device_id"]
    other = await sign_in(client, db_session, redis, "ravi@example.com")
    asha = await sign_in(client, db_session, redis, "asha@example.com")
    chat_id = uuid.UUID((await start(client)).json()["id"])

    assert await can_open(db_session, chat_id, asha)
    assert not await can_open(db_session, chat_id, other, device)
    assert not await can_open(db_session, chat_id, None, device)  # signed out, same browser


async def test_signing_in_keeps_the_chat_started_before(client, db_session, redis):
    chat_id = uuid.UUID((await start(client)).json()["id"])
    asha = await sign_in(client, db_session, redis, "asha@example.com")

    assert await can_open(db_session, chat_id, asha, client.cookies["device_id"])


async def test_three_chats_a_day_for_a_browser_and_for_an_account(client, db_session, redis):
    for _ in range(3):
        assert (await start(client)).status_code == 201
    assert (await start(client)).status_code == 429

    await sign_in(client, db_session, redis, "asha@example.com")
    for _ in range(3):
        assert (await start(client)).status_code == 201
    assert (await start(client)).status_code == 429


async def test_past_the_days_total_only_signed_in_passengers_can_chat(
    client, db_session, redis, monkeypatch
):
    monkeypatch.setattr(get_settings(), "recovery_anonymous_conversations_per_day_total", 2)
    for _ in range(2):
        assert (await start(client)).status_code == 201
        client.cookies.clear()  # a new browser each time
    assert (await start(client)).status_code == 429

    await sign_in(client, db_session, redis, "asha@example.com")
    assert (await start(client)).status_code == 201


async def test_chats_started_at_the_same_moment_share_the_limit(redis):
    class NoDatabase:
        def add(self, chat): ...
        async def flush(self): ...

    tries = [
        start_conversation(
            cast(AsyncSession, NoDatabase()), redis, Response(), None, "one browser", "203.0.113.7"
        )
        for _ in range(10)
    ]
    results = await asyncio.gather(*tries, return_exceptions=True)

    assert sum(isinstance(r, AssistantConversation) for r in results) == 3


@pytest.mark.parametrize("cookie", ["x" * 5000, '"\\000"'])
async def test_an_odd_device_cookie_is_harmless(client, cookie):
    response = await client.post(
        "/assistant/conversations", headers={"cookie": f"device_id={cookie}"}
    )
    assert response.status_code == 201


def events(response):
    lines = response.text.splitlines()
    return [json.loads(line[5:]) for line in lines if line.startswith("data:")]


@pytest.fixture
def model(monkeypatch):
    script = Script(answers=[], sent=[], choices=[])
    monkeypatch.setattr(assistant, "get_chat_model", lambda: script)
    return script


async def test_a_reply_is_streamed_and_the_chat_can_be_read_again(client, db_session, model):
    held, *_ = await make_items(db_session)
    code = held.reference_code
    chat_id = (await start(client)).json()["id"]
    url = f"/assistant/conversations/{chat_id}"
    look = use("search_found_items", query="purple zorbex")
    look.content = "Let me look."
    model.answers[:] = [save(colour="purple"), look, "Is this yours?"]

    response = await client.post(f"{url}/messages", json={"text": "my purple umbrella"})

    assert response.headers["content-type"].startswith("text/event-stream")
    assert "no-transform" in response.headers["cache-control"]  # or Next.js holds it back
    first, cards, last, end = events(response)
    assert (first["text"], last["text"]) == ("Let me look.", "\n\nIs this yours?")
    assert [i["reference_code"] for i in cards["items"]] == [code]
    assert set(cards["items"][0]) == PUBLIC_FIELDS
    assert end["draft"]["colour"] == "purple" and not end["finished"]

    chat = (await client.get(url)).json()
    assert [(m["role"], m["text"], len(m["items"])) for m in chat["messages"]] == [
        ("passenger", "my purple umbrella", 0),
        ("assistant", "Let me look.", 0),
        ("assistant", "Is this yours?", 1),
    ]
    assert chat["draft"]["colour"] == "purple"


async def test_nobody_else_can_read_or_continue_a_chat(client, model):
    url = f"/assistant/conversations/{(await start(client)).json()['id']}"
    client.cookies.clear()

    assert (await client.get(url)).status_code == 404
    assert (await client.post(f"{url}/messages", json={"text": "hi"})).status_code == 404
    assert model.sent == []


async def test_one_message_at_a_time(client, redis, model):
    chat_id = (await start(client)).json()["id"]
    url = f"/assistant/conversations/{chat_id}/messages"
    model.answers[:] = ["Which network?", "Which day?"]

    await redis.set(f"assistant_replying:{chat_id}", 1)  # as while a reply is being written
    assert (await client.post(url, json={"text": "my bag"})).status_code == 409
    await redis.delete(f"assistant_replying:{chat_id}")

    for _ in range(2):  # the second shows that the first let go
        assert (await client.post(url, json={"text": "my bag"})).status_code == 200


@pytest.mark.parametrize("text", ["  ", "x" * 1001])
async def test_an_empty_or_huge_message_is_refused(client, model, text):
    chat_id = (await start(client)).json()["id"]
    response = await client.post(
        f"/assistant/conversations/{chat_id}/messages", json={"text": text}
    )
    assert response.status_code == 422 and model.sent == []


async def test_a_new_chat_is_empty(client):
    chat_id = (await start(client)).json()["id"]
    chat = (await client.get(f"/assistant/conversations/{chat_id}")).json()
    assert chat["messages"] == [] and not chat["finished"]


async def test_a_message_moves_the_date_the_chat_is_deleted_from(client, db_session, model):
    chat_id = (await start(client)).json()["id"]
    chat = await db_session.get_one(AssistantConversation, uuid.UUID(chat_id))
    chat.last_message_at = long_ago = chat.created_at - timedelta(days=29)
    await db_session.commit()
    model.answers[:] = ["Which network?"]

    await client.post(f"/assistant/conversations/{chat_id}/messages", json={"text": "my bag"})

    await db_session.refresh(chat)
    assert chat.last_message_at > long_ago


TEXT = "A purple umbrella with a sticker."


@pytest.fixture
async def send_report(client, db_session, redis, model, queue):
    """Chats while signed out, signs in, and sends the report. Returns it and the job queued."""
    *_, op = await make_items(db_session)
    chat_id = (await start(client)).json()["id"]
    model.answers[:] = [
        save(english_text=TEXT, category_slug="umbrella", specific_details={"marks": "sticker"}),
        "Which day?",
    ]
    await client.post(f"/assistant/conversations/{chat_id}/messages", json={"text": "umbrella"})
    await sign_in(client, db_session, redis, "asha@example.com")

    async def send(text):
        fields = {"text": text, "lost_on": "2026-12-14", "lost_location": "Saket"}
        body = {"transit_operator_id": str(op.id), "conversation_id": chat_id} | fields
        assert (await client.post("/lost-reports", json=body)).status_code == 201
        [(job, _, _)] = queue.jobs
        report = await db_session.scalar(select(LostReport))
        await db_session.refresh(report)
        return report, job

    return send


async def test_an_unchanged_draft_opens_at_once_with_the_assistants_fields(send_report):
    report, job = await send_report(TEXT.replace(" with", "\r\nwith"))  # as a browser sends it

    assert (report.status, job) == ("open", "index_and_match_lost_report")
    assert (report.category_slug, report.specific_details) == ("umbrella", {"marks": "sticker"})
    for part in ("umbrella", "Saket", "sticker", "purple"):
        assert part in report.search_text


async def test_a_corrected_draft_is_read_again(send_report):
    report, job = await send_report("A green umbrella with a sticker.")

    assert (report.status, job) == ("processing", "extract_lost_report")
    assert report.category_slug is None and report.english_text is None


async def test_someone_elses_chat_adds_nothing_to_a_report(client, send_report):
    client.cookies.delete("device_id")

    report, job = await send_report(TEXT)

    assert (report.status, job) == ("processing", "extract_lost_report")
    assert report.category_slug is None
