"""Load the demo organisation: `python -m app.seed` (or `pnpm db:seed`).

`python -m app.seed --new-passwords` gives every existing staff account a fresh password, for
when the printed ones were lost.

Two operators (a metro with a central office and a railway zone without one), five counters,
their staff (CAPSTONE_ARCHITECTURE.md section 2) and the 300 demo items from
evals/lostfound/datasets/inventory.jsonl. Staff passwords are random and printed once, so no
working password lives in the repo. Runs only on an empty database.
"""

import asyncio
import json
import secrets
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pwdlib import PasswordHash
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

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
        "supervisor": "dmrc.supervisor",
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
        "supervisor": "nr.supervisor",
    },
]


async def seed(session: AsyncSession) -> dict[str, str] | None:
    """Add the demo organisation. Returns each new username's password, or None if the
    database already has operators."""
    if await session.scalar(select(exists().where(TransitOperator.id.is_not(None)))):
        return None

    hasher = PasswordHash.recommended()
    passwords: dict[str, str] = {}
    staff_by_counter: dict[str, StaffAccount] = {}

    def staff_account(username: str, **fields) -> StaffAccount:
        passwords[username] = secrets.token_urlsafe(12)
        return StaffAccount(
            username=username, password_hash=hasher.hash(passwords[username]), **fields
        )

    for entry in OPERATORS:
        operator = TransitOperator(**entry["operator"])
        session.add(operator)
        await session.flush()
        session.add(
            staff_account(entry["supervisor"], role="supervisor", transit_operator_id=operator.id)
        )
        for fields in entry["counters"]:
            service_counter = ServiceCounter(transit_operator_id=operator.id, **fields)
            session.add(service_counter)
            await session.flush()
            staff_by_counter[fields["short_code"]] = staff_account(
                f"{fields['short_code'].split('-')[0].lower()}.staff",
                role="counter_staff",
                transit_operator_id=operator.id,
                service_counter_id=service_counter.id,
            )
            session.add(staff_by_counter[fields["short_code"]])
    await session.flush()
    await _load_inventory(session, staff_by_counter)
    return passwords


async def _load_inventory(session: AsyncSession, staff_by_counter: dict[str, StaffAccount]) -> None:
    """Add the demo items as counter staff confirmed them, handed in over the past 45 days.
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
        staff = staff_by_counter[row.pop("counter")]
        unclaimed_at = handed_in + timedelta(days=unclaimed_after[staff.transit_operator_id])
        item = FoundItem(
            id=uuid.uuid4(),  # known before the insert, so the child rows need no flush per item
            reference_code=await next_reference_code(session, handed_in),
            created_at=handed_in,
            handed_in_at=handed_in,
            current_service_counter_id=staff.service_counter_id,
            status="unclaimed" if unclaimed_at < now else "held",
            reviewed_by_staff_id=staff.id,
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
                to_service_counter_id=staff.service_counter_id,
                recorded_by_staff_id=staff.id,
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


async def new_passwords(session: AsyncSession) -> dict[str, str]:
    """Give every staff account a fresh random password and return them by username."""
    hasher = PasswordHash.recommended()
    passwords: dict[str, str] = {}
    for account in await session.scalars(select(StaffAccount).order_by(StaffAccount.username)):
        passwords[account.username] = secrets.token_urlsafe(12)
        account.password_hash = hasher.hash(passwords[account.username])
    await session.flush()
    return passwords


async def _main(reset: bool) -> None:
    passwords = None
    async for session in session_scope():
        passwords = await (new_passwords(session) if reset else seed(session))
    if passwords is None:
        print("The database already has operators. Nothing was added.")
        print("Lost the passwords? Run again with --new-passwords.")
        return
    print("Staff accounts. Passwords are shown only now:")
    for username, password in passwords.items():
        print(f"  {username:<18} {password}")


if __name__ == "__main__":
    asyncio.run(_main(reset="--new-passwords" in sys.argv[1:]))
