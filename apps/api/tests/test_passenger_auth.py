import asyncio
import re

import pytest
from aiosmtplib import SMTPDataError, SMTPRecipientRefused, SMTPRecipientsRefused
from pydantic import SecretStr
from sqlalchemy import select

from app import auth
from core.db.models import PublicAccount


@pytest.fixture
def inbox(monkeypatch):
    """Codes 'emailed' so far, newest last."""
    codes: list[str] = []

    async def fake_send(to, subject, body):
        codes.append(re.findall(r"\d{6}", subject)[0])

    monkeypatch.setattr(auth, "send_email", fake_send)
    return codes


async def ask_code(client, email="Asha@Example.com"):
    return await client.post("/auth/public/code", json={"email": email})


async def verify(client, code, email="asha@example.com"):
    return await client.post("/auth/public/verify", json={"email": email, "code": code})


async def test_a_code_signs_the_passenger_in(client, db_session, inbox):
    assert (await ask_code(client)).status_code == 204

    response = await verify(client, inbox[-1])

    assert response.status_code == 200 and "session=" in response.headers["set-cookie"]
    assert (await client.get("/auth/public/me")).json() == {"email": "asha@example.com"}
    account = await db_session.scalar(select(PublicAccount))
    assert account.email == "asha@example.com" and account.is_email_verified


async def test_an_unverified_account_becomes_verified(client, db_session, inbox):
    db_session.add(PublicAccount(email="asha@example.com"))  # made at a counter, never confirmed
    await db_session.flush()
    await ask_code(client)

    assert (await verify(client, inbox[-1])).status_code == 200

    accounts = (await db_session.scalars(select(PublicAccount))).all()
    assert len(accounts) == 1
    await db_session.refresh(accounts[0])
    assert accounts[0].is_email_verified


async def test_a_new_code_replaces_the_old_one(client, inbox):
    await ask_code(client)
    await ask_code(client)
    old, new = inbox

    assert (await verify(client, old)).status_code == 401
    assert (await verify(client, new)).status_code == 200
    assert (await verify(client, new)).status_code == 401  # a code works once


async def test_five_wrong_codes_end_the_code(client, inbox):
    await ask_code(client)
    wrong = f"{(int(inbox[-1]) + 1) % 10**6:06d}"
    for _ in range(5):
        assert (await verify(client, wrong)).status_code == 401

    assert (await verify(client, inbox[-1])).status_code == 401


async def test_guesses_at_the_same_moment_share_the_limit(redis):
    code = await auth.issue_login_code(redis, "asha@example.com")
    assert code is not None
    wrong = f"{(int(code) + 1) % 10**6:06d}"

    await asyncio.gather(
        *(auth.check_login_code(redis, "asha@example.com", wrong) for _ in range(20))
    )

    assert not await auth.check_login_code(redis, "asha@example.com", code)


async def test_three_codes_per_email_per_hour(client, inbox):
    for _ in range(3):
        assert (await ask_code(client)).status_code == 204
    assert (await ask_code(client, "ASHA@example.com")).status_code == 429


async def test_staff_and_passenger_sessions_dont_mix(client, inbox, counter_staff):
    assert (await client.get("/auth/public/me")).status_code == 401  # a staff cookie
    await ask_code(client)
    await verify(client, inbox[-1])  # replaces the cookie with a passenger one
    assert (await client.get("/auth/staff/me")).status_code == 401


async def test_a_guess_for_an_email_with_no_code_leaves_nothing_behind(redis):
    assert not await auth.check_login_code(redis, "nobody@example.com", "123456")
    assert await redis.keys("login_code:*") == []


async def test_a_failed_email_doesnt_use_up_a_code(client, monkeypatch, redis):
    async def broken_send(to, subject, body):
        raise OSError("mail server down")

    monkeypatch.setattr(auth, "send_email", broken_send)
    for _ in range(3):
        assert (await ask_code(client)).status_code == 503

    assert await redis.get("login_codes_sent:asha@example.com") == b"0"
    assert await redis.keys("login_code:*") == []  # the unsent code can't be used


TO = "asha@example.com"


@pytest.mark.parametrize(
    ("error", "logged", "message"),
    [
        (
            SMTPDataError(550, f"5.7.1 Message to {TO} blocked"),
            "SMTPDataError 550 5.7.1",
            "try a different one",
        ),
        (
            SMTPRecipientsRefused([SMTPRecipientRefused(550, f"5.1.1 No such user {TO}", TO)]),
            "SMTPRecipientsRefused 550 5.1.1",
            "try a different one",
        ),
        (
            SMTPDataError(550, f"5.4.5 Daily user sending limit exceeded for {TO}"),
            "SMTPDataError 550 5.4.5",
            "Try again in a minute",
        ),
        (
            SMTPDataError(421, "4.7.0 Try again later"),
            "SMTPDataError 421 4.7.0",
            "Try again in a minute",
        ),
        (TimeoutError(), "TimeoutError", "Try again in a minute"),
    ],
)
async def test_a_failed_email_says_what_to_do_and_logs_only_codes(
    client, monkeypatch, caplog, error, logged, message
):
    async def fail(to, subject, body):
        raise error

    monkeypatch.setattr(auth, "send_email", fail)
    response = await ask_code(client)
    assert response.status_code == 503
    assert message in response.json()["detail"]
    assert f"email failed: {logged}" in caplog.messages
    assert "asha@" not in caplog.text


async def test_without_smtp_emails_are_refused_unless_logging_is_on(monkeypatch):
    from core.config import get_settings
    from core.notify.email import send_email
    from core.notify.letter import Letter

    monkeypatch.setattr(get_settings(), "recovery_smtp_url", SecretStr(""))
    monkeypatch.setattr(get_settings(), "recovery_log_emails", False)
    with pytest.raises(RuntimeError):
        await send_email("asha@example.com", "Your sign-in code is 123456", Letter("", "", ""))

    monkeypatch.setattr(get_settings(), "recovery_log_emails", True)
    await send_email(
        "asha@example.com", "Your sign-in code is 123456", Letter("", "", "")
    )  # logged
