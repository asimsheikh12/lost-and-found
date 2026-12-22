"""Messages to passengers, in the app and by email (CAPSTONE_ARCHITECTURE.md section 11).

`notify` writes the rows in the caller's transaction, so a message exists exactly when the change
it's about was saved. The worker emails what's pending every minute. Wording is fixed here and
filled with public fields only, so a message can't leak a hidden detail.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.db.models import Claim, MatchCandidate, Notification, PublicAccount
from core.lostfound.categories import CATEGORIES
from core.notify.email import send_email
from core.notify.letter import Letter

log = logging.getLogger(__name__)

# How long after the message was made each email try is due, so a mail server that's down for a
# few minutes doesn't use up every try. After the last one the row is `failed`.
TRIES_AFTER = (timedelta(0), timedelta(minutes=5), timedelta(hours=1))
ALERTS_SHOWN = 50
FOOTER = "This service is free. Staff will never ask you to pay. You don't need to reply."

# What a claimant reads. None of these mention the answers, so a rejection never tells an
# impostor which answers were wrong (section 16).
REJECTION_REASONS = {
    "proof_did_not_match": "The proof you showed didn't match the item.",
    "no_photo_id": "Staff need photo ID to hand an item over.",
    "could_not_confirm_owner": "Staff couldn't confirm that the item is yours.",
}


@dataclass
class Message:
    title: str
    body: str
    link: str  # a path on the website
    details: dict[str, str] = field(default_factory=dict)  # a box in the email


def closed_reason(reason: str, disposal_method: str | None) -> str:
    """Why a claim closed when the item left. Disposal wording depends on the method alone, and
    never repeats staff's own reason (status_reason is staff only)."""
    if reason == "disposed" and disposal_method == "other":
        return "Staff couldn't find this item, so it's no longer held."
    return {
        "returned": "This item has been handed over at the counter.",
        "collected_at_counter": "You collected this item at the counter.",
        "disposed": "This item was passed on under the operator's process for unclaimed items.",
        "voided_duplicate": "This listing was a duplicate. The same item is listed under another "
        "code.",
    }[reason]


def _claim_update(d: dict[str, Any]) -> Message:
    message = _claim_news(d)
    # Apart from the sentences: a summary is often two sentences of its own.
    message.details = {"Item": d["summary"], "Claim code": d["claim_code"]}
    return message


def _claim_news(d: dict[str, Any]) -> Message:
    code, link = d["claim_code"], f"/claims/{d['claim_id']}"
    ask = f"If you think this is wrong, contact the operator: {d['help_contact']}."
    match d["status"]:
        case "awaiting_staff_decision":
            body = {
                "on_shelf": f"The item is at {d['counter_name']}. Show staff claim code {code}, "
                "your photo ID and your proof. They check it and decide.",
                "in_transit": f"The item is on its way to {d['counter_name']}. Please don't "
                "travel yet. We'll tell you when it arrives.",
                "missing": f"Staff at {d['counter_name']} are locating the item. Please "
                "don't travel yet. We'll tell you when it's ready.",
            }[d["item_is"]]
            return Message(f"Your answers are in for claim {code}", body, link)
        case "approved":
            by = " by the person you named" if d.get("collected_by_other") else ""
            return Message(
                "Your item has been returned",
                f"It was collected from {d['counter_name']}{by}. This claim is finished and you "
                "don't need to do anything else. If this wasn't you or someone you sent, contact "
                f"the operator straight away: {d['help_contact']}.",
                link,
            )
        case "rejected":
            return Message(
                f"Claim {code} wasn't approved",
                f"{REJECTION_REASONS[d['rejection_reason_code']]} {ask}",
                link,
            )
        case "expired_unanswered" | "expired_no_show":
            why = (
                "the questions weren't answered"
                if d["status"] == "expired_unanswered"
                else "nobody came to collect the item"
            )
            return Message(f"Claim {code} has closed", f"It closed because {why} in time.", link)
        case "closed_item_unavailable":
            why = closed_reason(d["reason"], d["disposal_method"])
            if d["reason"] == "voided_duplicate":
                link = f"/items/{d['same_item']}"
                why += f" See {d['same_item']} and claim it there."
            if d["reason"] != "collected_at_counter":
                why += f" {ask}"
            return Message(f"Claim {code} has closed", why, link)
    raise ValueError(f"no wording for a claim that's {d['status']}")


def _item_place(template: str, d: dict[str, Any]) -> Message:
    claimed = "claim_id" in d
    item = "The item you claimed" if claimed else "The item that could be yours"
    link = f"/claims/{d['claim_id']}" if claimed else f"/items/{d['reference_code']}"
    what = f"{d['summary']}. Where to collect it: {d['counter_name']}, {d['location_note']}."
    if template == "item_moved" and d["in_transit"]:
        title = f"{item} is moving to {d['counter_name']}"
        return Message(title, f"{what} Check its page before you travel, in case it's late.", link)
    after = (
        f"Bring your photo ID and your proof, and show claim code {d['claim_code']}."
        if claimed
        else "If it's yours, start a claim before you travel."
    )
    return Message(f"{item} is at {d['counter_name']}", f"{what} {after}", link)


def _claim_reminder(d: dict[str, Any]) -> Message:
    link = f"/claims/{d['claim_id']}"
    if d["about"] == "answer":
        return Message(
            f"Answer the questions for claim {d['claim_code']} by {d['by']}",
            f"{d['summary']}. If the questions aren't answered by {d['by']}, the claim closes and "
            "counts as one of your tries.",
            link,
        )
    return Message(
        f"Collect by {d['by']}: claim {d['claim_code']}",
        f"{d['summary']}. Bring your photo ID and your proof to the counter. If nobody comes by "
        f"{d['by']}, the claim closes and counts as one of your tries.",
        link,
    )


def _report_expiring(d: dict[str, Any]) -> Message:
    next_step = (
        'Still looking? Press "Keep looking" on your page and we\'ll carry on.'
        if d["can_renew"]
        else "This report has already been extended. File a new report if you're still looking."
    )
    return Message(
        f"Your report {d['report_code']} closes on {d['closes_on']}",
        f"Nothing handed in has been confirmed as yours since you sent it on {d['filed_on']}. "
        f"{next_step}",
        "/me",
    )


def _report_expired(d: dict[str, Any]) -> Message:
    steps = " ".join(CATEGORIES[d["category_slug"] or "other"].next_steps)
    return Message(
        f"Your report {d['report_code']} has closed",
        "We've stopped checking new items against it. File a new report if you're still looking. "
        f"Other things you can do: {steps}",
        "/me",
    )


def render(template: str, data: dict[str, Any]) -> Message:
    if data.get("summary"):  # the wording adds its own full stop
        data = data | {"summary": data["summary"].rstrip(". ")}
    match template:
        case "match_found":
            # Messages from before networks were compared have no counter.
            where = (
                f"It's at {data['counter_name']}, {data['operator_name']}. "
                if "counter_name" in data
                else ""
            )
            return Message(
                f"A possible match for your report {data['report_code']}",
                f"This was handed in and could be yours: {data['summary']} "
                f"(ref {data['reference_code']}). {where}Open it and start a claim to check.",
                f"/items/{data['reference_code']}",
            )
        case "match_closed":
            return Message(
                f"No longer available: a match for your report {data['report_code']}",
                f"{data['summary']} (ref {data['reference_code']}) isn't available any more. Your "
                "report stays open and we're still checking new items. If you think this one was "
                f"yours, contact the operator: {data['help_contact']}.",
                "/me",
            )
        case "claim_update":
            return _claim_update(data)
        case "item_moved" | "item_ready":
            return _item_place(template, data)
        case "claim_reminder":
            return _claim_reminder(data)
        case "report_expiring":
            return _report_expiring(data)
        case "report_expired":
            return _report_expired(data)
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


# An email delayed by a mail outage can be overtaken: telling someone to collect an item that's
# gone would waste a journey. The newer message says what happened.
_OVERTAKEN = or_(
    and_(
        Notification.message_template != "match_closed",
        MatchCandidate.status != "released_to_reporter",
    ),
    and_(
        Claim.closed_at.is_not(None),
        or_(
            Notification.message_template.in_(("item_moved", "item_ready", "claim_reminder")),
            Notification.template_data["status"].astext == "awaiting_staff_decision",
        ),
    ),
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
        select(Notification, PublicAccount.email, _OVERTAKEN)
        .join(PublicAccount, PublicAccount.id == Notification.public_account_id)
        .outerjoin(MatchCandidate, MatchCandidate.id == Notification.match_candidate_id)
        .outerjoin(Claim, Claim.id == Notification.claim_id)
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
        message, email, overtaken = row
        if overtaken:  # the in-app one stays, with the newer one above it
            await session.delete(message)
            await session.commit()
            continue
        text = render(message.message_template, message.template_data)
        url = get_settings().recovery_web_url.rstrip("/") + text.link
        letter = Letter(text.title, text.body, FOOTER, text.details, ("See the details", url))
        try:
            await send_email(email, text.title, letter)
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
            "title": message.title,
            "body": f"{message.body} Item: {message.details['Item']}."
            if message.details
            else message.body,
            "link": message.link,
            "created_at": row.created_at,
            "is_read": row.read_at is not None,
        }
        for row in rows
        if (message := render(row.message_template, row.template_data))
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
