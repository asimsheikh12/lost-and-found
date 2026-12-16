import pytest
from sqlalchemy.exc import IntegrityError

from core.db.models import PublicAccount
from tests.factories import add, counter, operator, staff


@pytest.fixture
async def delhi(db_session):
    op = await add(db_session, operator())
    return op, await add(db_session, counter(op, "RCK-1"))


async def test_operator_policy_defaults(db_session, delhi):
    op, _ = delhi
    await db_session.refresh(op)
    assert (
        op.unclaimed_after_days,
        op.lost_report_expires_after_days,
        op.collector_data_retention_days,
        op.photo_retention_days,
        op.transfer_to_central_after_hours,
    ) == (30, 45, 90, 180, None)


async def test_valid_staff_accounts(db_session, delhi):
    op, rck = delhi
    await add(db_session, staff(op, "counter_staff", rck.id))
    await add(db_session, staff(op, "supervisor"))


@pytest.mark.parametrize(
    ("role", "has_counter", "constraint"),
    [
        ("counter_staff", False, "ck_staff_accounts_service_counter_matches_role"),
        ("supervisor", True, "ck_staff_accounts_service_counter_matches_role"),
        ("cleaner", False, "ck_staff_accounts_role"),
    ],
)
async def test_role_and_counter_must_agree(db_session, delhi, role, has_counter, constraint):
    op, rck = delhi
    with pytest.raises(IntegrityError, match=constraint):
        await add(db_session, staff(op, role, rck.id if has_counter else None))


async def test_staff_counter_must_belong_to_their_operator(db_session, delhi):
    _, rck = delhi
    other = await add(db_session, operator("Mumbai Metro"))
    with pytest.raises(
        IntegrityError, match="fk_staff_accounts_service_counter_id_service_counters"
    ):
        await add(db_session, staff(other, "counter_staff", rck.id))


async def test_one_central_office_per_operator(db_session, delhi):
    op, _ = delhi
    other = await add(db_session, operator("Mumbai Metro"))
    await add(db_session, counter(op, "KG-HQ", is_central_office=True))
    await add(db_session, counter(other, "MUM-HQ", is_central_office=True))
    with pytest.raises(IntegrityError, match="uq_service_counters_transit_operator_id_central"):
        await add(db_session, counter(op, "KG-HQ2", is_central_office=True))


async def test_one_public_account_per_email_in_any_case(db_session):
    await add(db_session, PublicAccount(email="asha@example.com"))
    with pytest.raises(IntegrityError, match="uq_public_accounts_email_lower"):
        await add(db_session, PublicAccount(email="Asha@Example.com"))
