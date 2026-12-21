from pwdlib import PasswordHash
from sqlalchemy import update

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
    }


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
