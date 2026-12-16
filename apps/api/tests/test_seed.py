from pwdlib import PasswordHash
from sqlalchemy import func, select

from app.seed import new_passwords, seed
from core.db.models import ServiceCounter, StaffAccount, TransitOperator


async def test_seed_loads_the_demo_organisation_once(db_session):
    passwords = await seed(db_session)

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
    new = await new_passwords(db_session)

    assert set(new) == set(old)
    hasher = PasswordHash.recommended()
    for account in await db_session.scalars(select(StaffAccount)):
        assert hasher.verify(new[account.username], account.password_hash)
        assert not hasher.verify(old[account.username], account.password_hash)
