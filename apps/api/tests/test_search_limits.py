import pytest
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError

from app import limits
from core.config import get_settings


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
