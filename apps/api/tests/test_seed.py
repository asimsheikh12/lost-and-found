from datetime import UTC, datetime, timedelta

from pwdlib import PasswordHash
from sqlalchemy import func, select

from app.seed import new_passwords, seed
from core.crypto import decrypt
from core.db.models import (
    FoundItem,
    FoundItemCustodyEvent,
    FoundItemHiddenDetail,
    ServiceCounter,
    StaffAccount,
    TransitOperator,
)


async def test_seed_loads_the_demo_organisation_once(db_session):
    passwords = await seed(db_session)
    assert passwords is not None

    counters = (await db_session.scalars(select(ServiceCounter))).all()
    assert len(counters) == 5
    assert {c.short_code for c in counters if c.is_central_office} == {"KSG-1"}
    assert await db_session.scalar(select(func.count()).select_from(TransitOperator)) == 2

    staff = {s.username: s for s in await db_session.scalars(select(StaffAccount))}
    assert set(staff) == set(passwords)
    assert len(staff) == 7  # one per counter and a supervisor per operator
    hasher = PasswordHash.recommended()
    assert hasher.verify(passwords["rck.staff"], staff["rck.staff"].password_hash)
    assert passwords["rck.staff"] not in staff["rck.staff"].password_hash

    assert await seed(db_session) is None  # a second run adds nothing
    assert await db_session.scalar(select(func.count()).select_from(StaffAccount)) == 7


async def test_new_passwords_replaces_every_staff_password(db_session):
    old = await seed(db_session)
    assert old is not None
    new = await new_passwords(db_session)

    assert set(new) == set(old)
    hasher = PasswordHash.recommended()
    for account in await db_session.scalars(select(StaffAccount)):
        assert hasher.verify(new[account.username], account.password_hash)
        assert not hasher.verify(old[account.username], account.password_hash)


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
