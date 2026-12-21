"""Load the stations: `python -m app.seed` (or `pnpm db:seed`).

Two operators (a metro with a central office and a railway zone without one), five counters and
one supervisor for all of it (CAPSTONE_ARCHITECTURE.md section 2). The supervisor's email and
password come from env vars. They create the counter staff in the app. The stations go into an
empty database only, but every run sets the supervisor again, which is how the password is changed.

Tests and evals also get the 300 made-up items from evals/lostfound/datasets/inventory.jsonl.
"""

import asyncio
import json
import secrets
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pwdlib import PasswordHash
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.crypto import encrypt
from core.db import session_scope
from core.db.models import (
    FoundItem,
    FoundItemCustodyEvent,
    FoundItemHiddenDetail,
    FoundItemVerificationQuestion,
    ServiceCounter,
    StaffAccount,
    TransitOperator,
)
from core.lostfound.categories import CATEGORIES
from core.lostfound.custody import next_reference_code
from core.lostfound.questions import most_specific

INVENTORY = Path(__file__).resolve().parents[3] / "evals/lostfound/datasets/inventory.jsonl"
IST = ZoneInfo("Asia/Kolkata")

METRO_HOURS = {
    day: [["06:00", "23:00"]] for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
}
MIN_PASSWORD = 12
ALWAYS_OPEN = {day: [["00:00", "24:00"]] for day in METRO_HOURS}


def _map(place: str) -> str:
    return f"https://www.google.com/maps/search/?api=1&query={place.replace(' ', '+')}"


# Operators get their real public helplines, where a stuck passenger should go. Counter phone
# numbers are placeholders, so a demo never sends anyone to a made-up number at a real station.
OPERATORS = [
    {
        "operator": {
            "name": "Delhi Metro Rail Corporation",
            "help_contact": "DMRC helpline 155370",
            "transfer_to_central_after_hours": 24,
        },
        "counters": [
            {
                "short_code": "RCK-1",
                "display_name": "Rajiv Chowk lost and found counter",
                "station_name": "Rajiv Chowk",
                "line_name": "Blue Line",
                "opening_hours": METRO_HOURS,
                "location_note": "Gate 5, next to the customer care desk",
                "map_url": _map("Rajiv Chowk Metro Station"),
                "phone": "011-0000-0101",
            },
            {
                "short_code": "KSG-1",
                "display_name": "Kashmere Gate central lost and found office",
                "station_name": "Kashmere Gate",
                "line_name": "Red Line",
                "opening_hours": METRO_HOURS,
                "location_note": "Concourse level, near Gate 2",
                "map_url": _map("Kashmere Gate Metro Station"),
                "phone": "011-0000-0102",
                "is_central_office": True,
            },
            {
                "short_code": "HKS-1",
                "display_name": "Hauz Khas lost and found counter",
                "station_name": "Hauz Khas",
                "line_name": "Yellow Line",
                "opening_hours": METRO_HOURS,
                "location_note": "Ticket hall, beside the Gate 3 exit",
                "map_url": _map("Hauz Khas Metro Station"),
                "phone": "011-0000-0103",
            },
        ],
    },
    {
        "operator": {
            "name": "Northern Railway, Delhi division",
            "help_contact": "Rail helpline 139",
            "transfer_to_central_after_hours": None,
        },
        "counters": [
            {
                "short_code": "NDLS-1",
                "display_name": "New Delhi, Platform 1 counter",
                "station_name": "New Delhi Railway Station",
                "line_name": None,
                "opening_hours": ALWAYS_OPEN,
                "location_note": "Platform 1, beside the enquiry office",
                "map_url": _map("New Delhi Railway Station"),
                "phone": "011-0000-0201",
            },
            {
                "short_code": "DLI-1",
                "display_name": "Old Delhi, Platform 1 counter",
                "station_name": "Old Delhi Railway Station",
                "line_name": None,
                "opening_hours": ALWAYS_OPEN,
                "location_note": "Platform 1, next to the station master's office",
                "map_url": _map("Old Delhi Railway Station"),
                "phone": "011-0000-0202",
            },
        ],
    },
]


async def set_supervisor(session: AsyncSession) -> StaffAccount:
    """Create the supervisor from the env vars, or give the existing one the password there.
    Without a password (tests, evals) nobody can sign in."""
    settings = get_settings()
    email = settings.recovery_supervisor_email.strip().lower()
    account = await session.scalar(select(StaffAccount).where(StaffAccount.username == email))
    if account is None:
        account = StaffAccount(username=email, role="supervisor")
        session.add(account)
    elif account.role != "supervisor" or not account.is_active:
        raise ValueError(f"{email} is deactivated or isn't a supervisor.")
    password = settings.recovery_supervisor_password.get_secret_value()
    account.password_hash = PasswordHash.recommended().hash(password or secrets.token_urlsafe(32))
    await session.flush()
    return account


async def seed(session: AsyncSession, *, items: bool = True) -> bool:
    """Add the stations, their supervisor and, for tests and evals, the made-up items. False if
    there are operators already."""
    if await session.scalar(select(exists().where(TransitOperator.id.is_not(None)))):
        return False
    counters: dict[str, ServiceCounter] = {}
    for entry in OPERATORS:
        operator = TransitOperator(**entry["operator"])
        session.add(operator)
        await session.flush()
        for fields in entry["counters"]:
            counters[fields["short_code"]] = ServiceCounter(
                transit_operator_id=operator.id, **fields
            )
    session.add_all(counters.values())
    await session.flush()
    supervisor = await set_supervisor(session)
    if items:
        await _load_inventory(session, counters, supervisor)
    return True


async def _load_inventory(
    session: AsyncSession,
    counters: dict[str, ServiceCounter],
    supervisor: StaffAccount,
) -> None:
    """Add the demo items as the supervisor confirmed them, handed in over the past 45 days.
    Items older than their operator's unclaimed_after_days are already unclaimed."""
    unclaimed_after = dict(
        (
            await session.execute(select(TransitOperator.id, TransitOperator.unclaimed_after_days))
        ).all()
    )
    now = datetime.now(IST)
    rows = []
    for line in INVENTORY.read_text().splitlines():
        row = json.loads(line)
        hour, minute = map(int, row.pop("time").split(":"))
        handed_in = (now - timedelta(days=row.pop("days_ago"))).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        rows.append((handed_in - timedelta(days=1) if handed_in > now else handed_in, row))
    # Reference numbers rise with hand-in time, as at a real counter.
    for handed_in, row in sorted(rows, key=lambda pair: pair[0]):
        counter = counters[row.pop("counter")]
        unclaimed_at = handed_in + timedelta(days=unclaimed_after[counter.transit_operator_id])
        item = FoundItem(
            id=uuid.uuid4(),  # known before the insert, so the child rows need no flush per item
            reference_code=await next_reference_code(session, handed_in),
            created_at=handed_in,
            handed_in_at=handed_in,
            current_service_counter_id=counter.id,
            status="unclaimed" if unclaimed_at < now else "held",
            reviewed_by_staff_id=supervisor.id,
            reviewed_at=handed_in + timedelta(minutes=20),
            latest_question_set_version=1,
            current_question_set_version=1,
            **{k: v for k, v in row.items() if k != "hidden_details"},
        )
        session.add(item)
        details = [
            FoundItemHiddenDetail(
                id=uuid.uuid4(),
                found_item_id=item.id,
                detail_kind=kind,
                value_encrypted=encrypt(value),
            )
            for kind, value in row["hidden_details"]
        ]
        session.add_all(details)
        # Template questions, as if the model were down: seeding makes no model calls.
        templates = CATEGORIES[row["category_slug"]].question_templates
        session.add_all(
            FoundItemVerificationQuestion(
                found_item_id=item.id,
                question_set_version=1,
                hidden_detail_id=detail.id,
                question_text=templates[detail.detail_kind],
                source="template",
                position=position,
            )
            for position, detail in enumerate(most_specific(details), 1)
        )
        session.add(
            FoundItemCustodyEvent(
                found_item_id=item.id,
                event_type="handed_in",
                to_service_counter_id=counter.id,
                recorded_by_staff_id=supervisor.id,
                created_at=handed_in,
            )
        )
        if item.status == "unclaimed":
            session.add(
                FoundItemCustodyEvent(
                    found_item_id=item.id, event_type="marked_unclaimed", created_at=unclaimed_at
                )
            )
    await session.flush()


async def _main() -> None:
    settings = get_settings()
    email = settings.recovery_supervisor_email.strip().lower()
    if (
        "@" not in email
        or len(settings.recovery_supervisor_password.get_secret_value()) < MIN_PASSWORD
    ):
        raise SystemExit(
            "Set RECOVERY_SUPERVISOR_EMAIL and RECOVERY_SUPERVISOR_PASSWORD in apps/api/.env "
            f"first (see .env.example). The password needs {MIN_PASSWORD} characters or more."
        )
    try:
        async with session_scope() as session:
            added = await seed(session, items=False)
            if not added:
                await set_supervisor(session)
    except ValueError as e:
        raise SystemExit(f"{e} Nothing was changed.") from e
    print("Added the stations." if added else "The stations are already there.")
    print(f"Supervisor: {email}, with the password from apps/api/.env.")


if __name__ == "__main__":
    asyncio.run(_main())
