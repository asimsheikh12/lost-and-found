"""Messages to passengers, in the app and by email (CAPSTONE_ARCHITECTURE.md section 11).

`notify` writes the rows in the caller's transaction, so a message exists exactly when the change
it's about was saved. The worker emails what's pending every minute. Wording is fixed here and
filled with public fields only, so a message can't leak a hidden detail.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import case, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.db.models import Notification, PublicAccount
from core.notify.email import send_email

log = logging.getLogger(__name__)

# How long after the message was made each email try is due, so a mail server that's down for a
# few minutes doesn't use up every try. After the last one the row is `failed`.
TRIES_AFTER = (timedelta(0), timedelta(minutes=5), timedelta(hours=1))
ALERTS_SHOWN = 50
FOOTER = "This service is free. Staff will never ask you to pay. You don't need to reply."


@dataclass
class Message:
    title: str
    body: str
    link: str  # a path on the website


def render(template: str, data: dict[str, Any]) -> Message:
    match template:
        case "match_found":
            return Message(
                f"A possible match for your report {data['report_code']}",
                f"This was handed in and could be yours: {data['summary']} "
                f"(ref {data['reference_code']}). See where it is and start a claim to check.",
                f"/items/{data['reference_code']}",
            )
    raise ValueError(f"no wording for {template}")


async def notify(
    session: AsyncSession,
    account_id: uuid.UUID,
    template: str,
    data: dict[str, Any],
    *,
    dedupe_key: str,
    **about: uuid.UUID,
) -> None:
    """One in-app and one email message. `about` is the one record it's about, such as
    match_candidate_id=... . A dedupe_key that was used before adds nothing."""
    render(template, data)  # a missing field fails here, not when the email goes out
    row = {
        "public_account_id": account_id,
        "message_template": template,
        "template_data": data,
        "dedupe_key": dedupe_key,
        **about,
    }
    await session.execute(
        insert(Notification)
        .values(
            [
                row | {"channel": "in_app", "delivery_status": "sent", "sent_at": func.now()},
                row | {"channel": "email", "delivery_status": "pending", "sent_at": None},
            ]
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key", "channel"])
    )


async def send_due_emails(session: AsyncSession) -> int:
    """Sends every email that's due, one transaction each, and returns how many went out. Two
    runs at once skip each other's rows. A crash between sending and saving sends that one email
    again, which beats losing it."""
    sent = 0
    wait = case(
        dict(enumerate(TRIES_AFTER)), value=Notification.failed_attempts, else_=TRIES_AFTER[-1]
    )
    due = (
        select(Notification, PublicAccount.email)
        .join(PublicAccount, PublicAccount.id == Notification.public_account_id)
        .where(
            Notification.channel == "email",
            Notification.delivery_status == "pending",
            Notification.created_at + wait <= func.now(),
        )
        .order_by(Notification.created_at)
        .limit(1)
        .with_for_update(of=Notification, skip_locked=True)
    )
    while row := (await session.execute(due)).first():
        message, email = row
        text = render(message.message_template, message.template_data)
        url = get_settings().recovery_web_url.rstrip("/") + text.link
        try:
            await send_email(email, text.title, f"{text.body}\n\n{url}\n\n{FOOTER}")
        except Exception as e:  # mail server down, slow, not set up, or refusing the address
            log.error("alert %s failed: %s", message.id, type(e).__name__)  # no address
            message.failed_attempts += 1
            message.last_error = type(e).__name__
            if message.failed_attempts >= len(TRIES_AFTER):
                message.delivery_status = "failed"
        else:
            message.delivery_status = "sent"
            message.sent_at = func.now()
            sent += 1
        await session.commit()
    return sent


async def alerts_of(session: AsyncSession, account: PublicAccount) -> list[dict[str, Any]]:
    """The passenger's newest alerts for /me."""
    rows = await session.scalars(
        select(Notification)
        .where(Notification.public_account_id == account.id, Notification.channel == "in_app")
        .order_by(Notification.created_at.desc())
        .limit(ALERTS_SHOWN)
    )
    return [
        {
            "id": row.id,
            **vars(render(row.message_template, row.template_data)),
            "created_at": row.created_at,
            "is_read": row.read_at is not None,
        }
        for row in rows
    ]


async def mark_read(session: AsyncSession, alert_id: uuid.UUID, account: PublicAccount) -> None:
    """Raises LookupError for someone else's alert."""
    marked = await session.scalar(
        update(Notification)
        .where(
            Notification.id == alert_id,
            Notification.public_account_id == account.id,
            Notification.channel == "in_app",
        )
        .values(read_at=func.coalesce(Notification.read_at, func.now()))
        .returning(Notification.id)
    )
    if marked is None:
        raise LookupError(alert_id)
