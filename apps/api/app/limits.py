"""Request limits counted in Redis (CAPSTONE_ARCHITECTURE.md section 14)."""

import logging
from ipaddress import IPv6Address, ip_address, ip_network
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.deps import get_redis
from core.config import get_settings

log = logging.getLogger(__name__)


async def over_limit(redis: Redis, key: str, limit: int, seconds: int) -> bool:
    """Counts one more for `key`. The count starts again `seconds` after its first. Counting
    before comparing means requests at the same moment can't all slip under the limit."""
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, seconds, nx=True)
        count, _ = await pipe.execute()
    return count > limit


def visitor(request: Request) -> str:
    """The visitor's internet address. uvicorn takes it from X-Forwarded-For when the request
    comes from a server in FORWARDED_ALLOW_IPS, which is our web server."""
    host = request.client.host if request.client else ""
    try:
        address = ip_address(host)
    except ValueError:  # a made-up header: those all share one limit
        return "unknown"
    if isinstance(address, IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        # One home or phone gets a whole /64 and could use a new address for every request.
        return str(ip_network((address, 64), strict=False))
    return host


async def _limit_visits(request: Request, redis: Redis, kind: str, times: int = 1) -> None:
    settings = get_settings()
    who = visitor(request)
    try:
        # One after the other: a refused burst must not use up the hour as well.
        over = await over_limit(
            redis, f"{kind}_minute:{who}", settings.recovery_search_per_ip_minute * times, 60
        ) or await over_limit(
            redis, f"{kind}_hour:{who}", settings.recovery_search_per_ip_hour * times, 3600
        )
    except RedisError as e:  # search must work without it
        log.warning("lookup limit skipped: %s", type(e).__name__)
        return
    if over:
        raise HTTPException(
            429,
            "There are too many searches from your network right now. Try again in a few minutes.",
        )


async def limit_lookups(request: Request, redis: Annotated[Redis, Depends(get_redis)]) -> None:
    """429 when one address searches or opens items much faster than people do. There's no limit
    per browser: a script drops its cookies. Many phones can share an address, so it's high."""
    await _limit_visits(request, redis, "lookups")


async def limit_photos(request: Request, redis: Annotated[Redis, Depends(get_redis)]) -> None:
    """The same for item photos, counted apart so that seeing results doesn't use up searches.
    Ten times higher: one search shows up to ten photos."""
    await _limit_visits(request, redis, "photos", 10)


async def limit_staff_logins(request: Request, redis: Annotated[Redis, Depends(get_redis)]) -> None:
    """429 when one address signs in far more often than a station does. The limit per username
    can't stop one password being tried on many usernames. It also caps the slow hashing."""
    limit = get_settings().recovery_staff_logins_per_ip_hour
    if await over_limit(redis, f"staff_logins_from:{visitor(request)}", limit, 3600):
        raise HTTPException(
            429, "There are too many sign-ins from your network. Wait a while and try again."
        )


async def limit_codes(request: Request, redis: Annotated[Redis, Depends(get_redis)]) -> None:
    """429 when one address asks for many sign-in codes, so nobody can use us to fill strangers'
    inboxes. The limit per email can't stop that: every email is a new one."""
    limit = get_settings().recovery_login_codes_per_ip_hour
    if await over_limit(redis, f"login_codes_from:{visitor(request)}", limit, 3600):
        raise HTTPException(
            429, "Too many codes were asked for from your network. Try again in an hour."
        )
