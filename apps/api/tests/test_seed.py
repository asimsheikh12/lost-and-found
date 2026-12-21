from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from pwdlib import PasswordHash
from pydantic import SecretStr
from sqlalchemy import func, select

from app import seed as seed_script
from app.seed import seed, set_supervisor
from core.config import get_settings
from core.crypto import decrypt
from core.db.models import (
    FoundItem,
    FoundItemCustodyEvent,
    FoundItemHiddenDetail,
    ServiceCounter,
    StaffAccount,
    TransitOperator,
)


def set_login(monkeypatch, email, password):
    monkeypatch.setattr(get_settings(), "recovery_supervisor_email", email)
    monkeypatch.setattr(get_settings(), "recovery_supervisor_password", SecretStr(password))


async def test_seed_loads_the_demo_organisation_once(db_session, monkeypatch):
    set_login(monkeypatch, " Boss@Example.com ", "first-password")
    assert await seed(db_session) is True

    counters = (await db_session.scalars(select(ServiceCounter))).all()
    assert len(counters) == 5
    assert {c.short_code for c in counters if c.is_central_office} == {"KSG-1"}
    assert await db_session.scalar(select(func.count()).select_from(TransitOperator)) == 2

    # Only the supervisor: they create the counter staff.
    [boss] = await db_session.scalars(select(StaffAccount))
    assert (boss.username, boss.role) == ("boss@example.com", "supervisor")
    assert PasswordHash.recommended().verify("first-password", boss.password_hash)

    assert await seed(db_session) is False  # a second run adds nothing
    assert await db_session.scalar(select(func.count()).select_from(StaffAccount)) == 1


async def test_running_again_changes_the_password_but_never_takes_over_an_account(
    db_session, monkeypatch
):
    set_login(monkeypatch, "boss@example.com", "first-password")
    await seed(db_session)
    set_login(monkeypatch, "boss@example.com", "second-password")
    boss = await set_supervisor(db_session)

    hasher = PasswordHash.recommended()
    assert hasher.verify("second-password", boss.password_hash)
    assert not hasher.verify("first-password", boss.password_hash)

    boss.is_active = False
    await db_session.flush()
    with pytest.raises(ValueError, match="deactivated"):
        await set_supervisor(db_session)


@pytest.mark.parametrize(
    ("email", "password"), [("boss@example.com", ""), ("boss", "long-enough-password")]
)
async def test_the_seed_command_needs_a_real_login(monkeypatch, email, password):
    set_login(monkeypatch, email, password)
    monkeypatch.setattr(seed_script, "session_scope", None)  # it stops before the database
    with pytest.raises(SystemExit, match="RECOVERY_SUPERVISOR_EMAIL"):
        await seed_script._main()


async def test_the_seed_command_adds_stations_but_no_made_up_items(db_session, monkeypatch, capsys):
    @asynccontextmanager
    async def scope():
        yield db_session

    set_login(monkeypatch, "boss@example.com", "long-enough-password")
    monkeypatch.setattr(seed_script, "session_scope", scope)
    await seed_script._main()
    assert "Added the stations." in capsys.readouterr().out
    assert await db_session.scalar(select(func.count()).select_from(ServiceCounter)) == 5
    assert await db_session.scalar(select(func.count()).select_from(FoundItem)) == 0


async def test_seed_loads_the_demo_inventory(db_session):
    await seed(db_session)

    items = {i.id: i for i in await db_session.scalars(select(FoundItem))}
    assert len(items) == 300
    assert {i.status for i in items.values()} == {"held", "unclaimed"}
    by_time = sorted(items.values(), key=lambda i: i.handed_in_at)
    assert [i.reference_code for i in by_time] == sorted(i.reference_code for i in by_time)
    now = datetime.now(UTC)
    for item in items.values():
        assert (item.status == "unclaimed") == (now - item.handed_in_at > timedelta(days=30))

    events = (await db_session.execute(select(FoundItemCustodyEvent.event_type))).scalars().all()
    assert events.count("handed_in") == 300
    assert events.count("marked_unclaimed") == sum(i.status == "unclaimed" for i in items.values())

    # A hidden detail in the public text would hand impostors the answer (section 10).
    for detail in await db_session.scalars(select(FoundItemHiddenDetail)):
        value = decrypt(detail.value_encrypted)
        assert value.lower() not in items[detail.found_item_id].public_text.lower()
