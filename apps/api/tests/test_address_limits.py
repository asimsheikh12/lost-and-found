import pytest
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError

from app import auth, limits
from core.config import get_settings
from tests.test_auth import PASSWORD, make_staff
from tests.test_claim_flow import sign_in


@pytest.fixture
def from_address(client):
    """from_address("1.2.3.4") gives a client on that address, with no cookies to tell it by."""
    app = client._transport.app

    def make(address):
        return AsyncClient(
            transport=ASGITransport(app=app, client=(address, 1)), base_url="https://test"
        )

    return make


@pytest.fixture(autouse=True)
def small_limits(monkeypatch):
    monkeypatch.setattr(get_settings(), "recovery_search_per_ip_minute", 3)
    monkeypatch.setattr(get_settings(), "recovery_search_per_ip_hour", 5)
    monkeypatch.setattr(get_settings(), "recovery_assistant_conversations_per_ip_day", 2)
    monkeypatch.setattr(get_settings(), "recovery_anonymous_conversations_per_day_total", 3)
    monkeypatch.setattr(get_settings(), "recovery_login_codes_per_ip_hour", 2)
    monkeypatch.setattr(get_settings(), "recovery_staff_login_max_tries", 2)


async def search(c):
    return (await c.get("/search", params={"q": "bag"})).status_code


async def test_searches_and_item_pages_share_one_limit_per_address(from_address):
    script, neighbour = from_address("203.0.113.7"), from_address("203.0.113.8")
    assert [await search(script) for _ in range(2)] == [200, 200]
    assert (await script.get("/items/LF-2026-00001")).status_code == 404
    assert await search(script) == 429
    assert (await script.get("/items/LF-2026-00001")).status_code == 429

    assert await search(neighbour) == 200
    assert (await script.get("/service-counters")).status_code == 200  # pages still load


async def test_waiting_a_minute_helps_until_the_hour_is_used_up(from_address, redis):
    script = from_address("203.0.113.7")
    seen = []
    for _ in range(3):
        seen += [await search(script) for _ in range(4)]
        await redis.delete("lookups_minute:203.0.113.7")  # a minute later
    # 3 of 4, then the 2 left in the hour: refused searches didn't use any of it up
    assert seen == [200, 200, 200, 429, 200, 200, 429, 429] + [429] * 4
    assert 0 < await redis.ttl("lookups_hour:203.0.113.7") <= 3600


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("2001:db8:1:2::1", "2001:db8:1:2:ffff::9", True),  # one home's range
        ("2001:db8:1:2::1", "2001:db8:1:3::1", False),
        ("::ffff:203.0.113.7", "203.0.113.7", True),
        ("made-up", "also made up", True),
    ],
)
async def test_which_addresses_count_as_one(from_address, one, other, same):
    for _ in range(3):
        assert await search(from_address(one)) == 200
    assert await search(from_address(other)) == (429 if same else 200)


async def test_search_works_when_redis_is_down(client, monkeypatch):
    async def down(*args):
        raise ConnectionError

    monkeypatch.setattr(limits, "over_limit", down)
    assert await search(client) == 200


async def test_clearing_cookies_doesnt_use_up_everyones_chats(from_address, db_session, redis):
    async def start(c):
        c.cookies.clear()
        return (await c.post("/assistant/conversations")).status_code

    script, neighbour = from_address("203.0.113.7"), from_address("203.0.113.8")
    assert [await start(script) for _ in range(6)] == [201, 201, 429, 429, 429, 429]
    assert await start(neighbour) == 201  # the refused ones didn't count towards the 3 in all
    assert await start(neighbour) == 429

    await sign_in(script, db_session, redis, "asha@example.com")  # an account has its own limit
    assert (await script.post("/assistant/conversations")).status_code == 201


async def test_one_address_cant_send_codes_to_endless_emails(from_address, monkeypatch):
    sent = []

    async def fake_send(to, *args):
        sent.append(to)

    monkeypatch.setattr(auth, "send_email", fake_send)

    async def ask(c, email):
        return (await c.post("/auth/public/code", json={"email": email})).status_code

    script, neighbour = from_address("203.0.113.7"), from_address("203.0.113.8")
    assert [await ask(script, f"{n}@example.com") for n in range(3)] == [204, 204, 429]
    assert await ask(neighbour, "3@example.com") == 204
    assert sent == ["0@example.com", "1@example.com", "3@example.com"]


@pytest.fixture
async def login(db_session):
    """login(client, username) tries a wrong password, or the right one with right=True."""
    await make_staff(db_session)
    await db_session.commit()

    async def attempt(c, username="rck.staff", right=False):
        body = {"username": username, "password": PASSWORD if right else "wrong"}
        return (await c.post("/auth/staff/login", json=body)).status_code

    return attempt


async def test_staff_passwords_cant_be_guessed_without_end(from_address, login, redis):
    thief, counter = from_address("203.0.113.7"), from_address("203.0.113.8")
    assert [await login(thief, u) for u in ("rck.staff", "RCK.staff", " rck.staff")] == [
        401,
        401,
        429,
    ]
    assert await login(thief, right=True) == 429  # or a guess would still be told it's right
    assert [await login(thief, "nobody") for _ in range(3)] == [401, 401, 429]  # looks the same

    assert await login(counter, right=True) == 200  # the real staff member isn't locked out
    assert await login(thief, "boss@metro.example", right=True) == 200

    [key] = await redis.keys("staff_login_tries:*:rck.staff")
    assert 0 < await redis.ttl(key) <= 15 * 60


async def test_signing_in_clears_the_wrong_tries(from_address, login):
    counter = from_address("203.0.113.8")
    for _ in range(3):  # a typo before every sign-in, all morning
        assert await login(counter) == 401
        assert await login(counter, right=True) == 200


async def test_one_address_cant_try_many_usernames(from_address, login, monkeypatch):
    monkeypatch.setattr(get_settings(), "recovery_staff_logins_per_ip_hour", 3)
    thief = from_address("203.0.113.7")
    assert [await login(thief, f"guess{i}") for i in range(4)] == [401, 401, 401, 429]
    assert await login(from_address("203.0.113.8"), right=True) == 200
