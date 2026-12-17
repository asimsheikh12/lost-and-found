import asyncio
import uuid

import pytest
from fastapi import HTTPException, Response

from app.assistant import own_conversation, start_conversation
from core.config import get_settings
from core.db.models import AssistantConversation
from tests.test_claim_flow import sign_in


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
        start_conversation(NoDatabase(), redis, Response(), None, "one browser") for _ in range(10)
    ]
    results = await asyncio.gather(*tries, return_exceptions=True)

    assert sum(isinstance(r, AssistantConversation) for r in results) == 3


@pytest.mark.parametrize("cookie", ["x" * 5000, '"\\000"'])
async def test_an_odd_device_cookie_is_harmless(client, cookie):
    response = await client.post(
        "/assistant/conversations", headers={"cookie": f"device_id={cookie}"}
    )
    assert response.status_code == 201
