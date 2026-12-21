import re

import pytest
from pwdlib import PasswordHash
from sqlalchemy import update

from app import auth
from core.db.models import StaffAccount
from tests import factories

PASSWORD = "the right password"


async def make_staff(db_session):
    """rck.staff at one counter and boss@metro.example over them all, both with PASSWORD."""
    op = await factories.add(db_session, factories.operator("Delhi Metro Rail Corporation"))
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    password_hash = PasswordHash.recommended().hash(PASSWORD)
    for username, role, counter_id in (
        ("rck.staff", "counter_staff", counter.id),
        ("boss@metro.example", "supervisor", None),
    ):
        account = factories.staff(op, role, counter_id)
        account.username, account.password_hash = username, password_hash
        await factories.add(db_session, account)


async def sign_in(client, db_session, username="rck.staff"):
    await make_staff(db_session)
    return await client.post("/auth/staff/login", json={"username": username, "password": PASSWORD})


async def test_sign_in_sets_a_session_that_opens_staff_routes(client, db_session, redis):
    response = await sign_in(client, db_session)

    assert response.status_code == 200
    assert response.json()["counter_name"] == "RCK-1 counter"
    cookie = response.headers["set-cookie"]
    assert all(flag in cookie for flag in ("HttpOnly", "Secure", "SameSite=lax"))
    session_id = client.cookies["session"]
    assert await redis.keys("session:*") and not await redis.exists(f"session:{session_id}")

    me = await client.get("/auth/staff/me")
    assert me.json()["username"] == "rck.staff"


async def test_a_supervisor_signs_in_with_an_email_and_has_no_counter(client, db_session):
    response = await sign_in(client, db_session, " Boss@Metro.example")  # as a phone types it
    assert response.json() | {"username": None} == {
        "username": None,
        "role": "supervisor",
        "operator_name": None,  # they cover every operator
        "counter_name": None,
        "must_change_password": False,
    }
    # Theirs is an env var, which the next seed would put back.
    body = {"current_password": PASSWORD, "new_password": "another password"}
    assert (await client.post("/auth/staff/password", json=body)).status_code == 403


async def test_wrong_password_and_unknown_user_get_the_same_answer(client, db_session):
    await make_staff(db_session)
    wrong = await client.post("/auth/staff/login", json={"username": "rck.staff", "password": "x"})
    unknown = await client.post("/auth/staff/login", json={"username": "nobody", "password": "x"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert "session" not in client.cookies


async def test_sign_out_ends_the_session_in_redis(client, db_session):
    await sign_in(client, db_session)
    stolen = client.cookies["session"]

    assert (await client.post("/auth/logout")).status_code == 204
    client.cookies["session"] = stolen  # a copy of the cookie kept by someone else
    assert (await client.get("/auth/staff/me")).status_code == 401


async def test_deactivated_staff_lose_access_at_once(client, db_session):
    await sign_in(client, db_session)
    await db_session.execute(
        update(StaffAccount).where(StaffAccount.username == "rck.staff").values(is_active=False)
    )
    assert (await client.get("/auth/staff/me")).status_code == 401


async def test_no_cookie_or_a_made_up_one_is_refused(client):
    assert (await client.get("/auth/staff/me")).status_code == 401
    client.cookies["session"] = "made-up"
    assert (await client.get("/auth/staff/me")).status_code == 401


@pytest.fixture
def links(monkeypatch):
    """(address, token) of each reset link emailed so far."""
    sent: list[tuple[str, str]] = []

    async def send(to, subject, letter):
        sent.append((to, re.findall(r"/staff/reset-password\?token=(\S+)", letter.text)[0]))

    monkeypatch.setattr(auth, "send_email", send)
    return sent


async def forgot(client, email):
    return await client.post("/auth/staff/forgot-password", json={"email": email})


async def reset(client, token, password="my own password"):
    body = {"token": token, "new_password": password}
    return (await client.post("/auth/staff/reset-password", json=body)).status_code


async def staff_with_email(db_session, **values):
    await make_staff(db_session)
    await db_session.execute(
        update(StaffAccount)
        .where(StaffAccount.username == "rck.staff")
        .values(username="asha@example.com", **values)
    )
    await db_session.commit()


async def test_a_reset_link_works_once_and_ends_every_session(client, db_session, redis, links):
    await staff_with_email(db_session, must_change_password=True)
    old = {"username": "asha@example.com", "password": PASSWORD}
    assert (await client.post("/auth/staff/login", json=old)).status_code == 200
    guess = old | {"password": "a guess"}
    # Forgets it, and guesses until locked out.
    guesses = [await client.post("/auth/staff/login", json=guess) for _ in range(11)]
    assert guesses[-1].status_code == 429

    assert (await forgot(client, "Asha@Example.com")).status_code == 204
    [(address, token)] = links
    assert address == "asha@example.com"
    assert not [key for key in await redis.keys("*") if token.encode() in key]  # only its hash
    [key] = await redis.keys("staff_password_reset:*")
    assert 0 < await redis.ttl(key) <= 30 * 60

    assert await reset(client, token, "too short") == 422  # doesn't use the link up
    assert await reset(client, token) == 204
    assert await reset(client, token, "a second password") == 409
    db_session.expire_all()  # every real request has its own session; tests share one
    assert (await client.get("/auth/staff/me")).status_code == 401
    assert (await client.post("/auth/staff/login", json=old)).status_code == 401
    new = old | {"password": "my own password"}
    signed_in = await client.post("/auth/staff/login", json=new)
    assert signed_in.status_code == 200 and not signed_in.json()["must_change_password"]


async def test_forgot_password_never_tells_who_has_an_account(client, db_session, links):
    await staff_with_email(db_session, is_active=False)
    answers = [
        await forgot(client, email)
        # No account, a deactivated one, and the supervisor, whose password is an env var.
        for email in ("nobody@example.com", "asha@example.com", "boss@metro.example")
    ]
    assert [(a.status_code, a.content) for a in answers] == [(204, b"")] * 3
    assert links == []

    for _ in range(2):
        assert (await forgot(client, "nobody@example.com")).status_code == 204
    assert (await forgot(client, "nobody@example.com")).status_code == 429  # as for a real one


async def test_a_reset_link_stops_working_when_the_account_changes(client, db_session, links):
    await staff_with_email(db_session)
    for change in ({"password_hash": "another"}, {"is_active": False}):
        await forgot(client, "asha@example.com")
        await db_session.execute(
            update(StaffAccount).where(StaffAccount.username == "asha@example.com").values(**change)
        )
        await db_session.commit()
        db_session.expire_all()
        assert await reset(client, links[-1][1]) == 409
    assert len(links) == 2
    assert await reset(client, "made-up") == 409


async def test_an_email_that_cant_go_out_gives_the_same_answer(client, db_session, monkeypatch):
    async def broken(*_):
        raise TimeoutError

    monkeypatch.setattr(auth, "send_email", broken)
    await staff_with_email(db_session)
    assert (await forgot(client, "asha@example.com")).status_code == 204
