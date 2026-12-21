"""The supervisor page (CAPSTONE_ARCHITECTURE.md section 14, GET /supervisor/overview): lists a
supervisor reads to spot stuck items and misuse, across every operator. Nothing here decides
anything by itself; a person reads the lists.
"""

import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from core.config import get_settings
from core.db.models import (
    DRAFT_STATUSES,
    OPEN_CLAIM_STATUSES,
    AccessEvent,
    Claim,
    FoundItem,
    LostReport,
    MatchCandidate,
    Notification,
    PublicAccount,
    ServiceCounter,
    StaffAccount,
    TransitOperator,
)
from core.lostfound.codes import mask_email, show_code

Visible = Callable[[Any], ColumnElement[bool]]  # scopes a counter column to the supervisor

_here = aliased(ServiceCounter)
_going = aliased(ServiceCounter)

# A recommendation that didn't back the handover. Approving one isn't wrong, but a pattern is.
AGAINST_RECOMMENDATION = ("unlikely_owner", "needs_more_proof", "manual_check")
VIEWS_DAYS = 14  # hidden-detail views outside a claim, per staff member per day
APPROVALS_DAYS = 30  # also for returns and decisions by recommendation
REPORTS_DAYS = 30  # walk-in reports per staff member
ALERTS_DAYS = 30  # alerts passengers ruled out, and emails that never went out
NEAR_UNCLAIMED_DAYS = 7  # held items that turn unclaimed this soon
FAILED_SHOWN = 100  # a mail outage can fail every email at once


async def overview(session: AsyncSession, visible: Visible, now: datetime) -> dict[str, Any]:
    on_shelf = visible(FoundItem.current_service_counter_id)
    keep_days = (
        select(TransitOperator.unclaimed_after_days)
        .where(TransitOperator.id == _here.transit_operator_id)
        .scalar_subquery()
    )
    unclaimed_on = FoundItem.handed_in_at + func.make_interval(0, 0, 0, keep_days)
    return {
        "counters": await _counters(session, visible),
        "overdue_transfers": await _overdue(session, on_shelf, now),
        "missing": await _items(session, on_shelf, FoundItem.missing_from_shelf_at),
        "paused": await _items(session, on_shelf, FoundItem.claims_paused_at),
        "unclaimed": await _items(
            session, on_shelf, FoundItem.handed_in_at, FoundItem.status == "unclaimed"
        ),
        "near_unclaimed": await _items(
            session,
            on_shelf,
            unclaimed_on,
            FoundItem.status == "held",
            unclaimed_on <= now + timedelta(days=NEAR_UNCLAIMED_DAYS),
        ),
        "flagged_accounts": await _flagged(session, on_shelf),
        "assisted_by_item": await _assisted_by_item(session, on_shelf),
        "assisted_by_staff": await _assisted_by_staff(session),
        "assisted_by_account": await _assisted_by_account(session, on_shelf),
        "views_outside_claims": await _views(session, on_shelf, now),
        "approvals_against_recommendation": await _approvals(session, on_shelf, now),
        "returns": await _returns(session, on_shelf, now),
        "decisions_by_recommendation": await _decisions(session, on_shelf, now),
        "reports_by_staff": await _reports_by_staff(session, now),
        "alerts": await _alerts(session, on_shelf, now),
        "failed_emails": await _failed_emails(session, now),
    }


async def _counters(session: AsyncSession, visible: Visible) -> list[dict[str, Any]]:
    """Each counter with the items on its shelf and the drafts it hasn't reviewed yet."""
    held = func.count(FoundItem.id).filter(FoundItem.status.in_(("held", "unclaimed")))
    drafts = func.count(FoundItem.id).filter(FoundItem.status.in_(DRAFT_STATUSES))
    rows = await session.execute(
        select(ServiceCounter.display_name, held, drafts)
        .outerjoin(FoundItem, FoundItem.current_service_counter_id == ServiceCounter.id)
        .where(visible(ServiceCounter.id))
        .group_by(ServiceCounter.id)
        .order_by(ServiceCounter.display_name)
    )
    return [{"counter_name": name, "held": h, "drafts": d} for name, h, d in rows]


async def _items(
    session: AsyncSession, on_shelf: ColumnElement[bool], since: Any, *where: Any
) -> list[dict[str, Any]]:
    """Items where `since` is set (or matching `where`), oldest first."""
    rows = await session.execute(
        select(FoundItem.reference_code, FoundItem.public_summary, _here.display_name, since)
        .join(_here, _here.id == FoundItem.current_service_counter_id)
        .where(on_shelf, since.is_not(None), *where)
        .order_by(since)
    )
    return [
        {"reference_code": ref, "summary": summary, "counter_name": counter, "since": at}
        for ref, summary, counter, at in rows
    ]


async def _overdue(
    session: AsyncSession, on_shelf: ColumnElement[bool], now: datetime
) -> list[dict[str, Any]]:
    """Transfers that haven't arrived in time, with how many claimants are waiting."""
    cutoff = now - timedelta(hours=get_settings().recovery_transfer_overdue_hours)
    open_claims = (
        select(func.count())
        .where(Claim.found_item_id == FoundItem.id, Claim.status.in_(OPEN_CLAIM_STATUSES))
        .scalar_subquery()
    )
    rows = await session.execute(
        select(
            FoundItem.reference_code,
            FoundItem.public_summary,
            _here.display_name,
            _going.display_name,
            FoundItem.transfer_sent_at,
            open_claims,
        )
        .join(_here, _here.id == FoundItem.current_service_counter_id)
        .join(_going, _going.id == FoundItem.destination_service_counter_id)
        .where(on_shelf, FoundItem.status == "in_transit", FoundItem.transfer_sent_at <= cutoff)
        .order_by(FoundItem.transfer_sent_at)
    )
    return [
        {
            "reference_code": ref,
            "summary": summary,
            "counter_name": source,
            "destination_name": destination,
            "sent_at": sent_at,
            "open_claims": waiting,
        }
        for ref, summary, source, destination, sent_at, waiting in rows
    ]


async def _flagged(session: AsyncSession, on_shelf: ColumnElement[bool]) -> list[dict[str, Any]]:
    """Flagged accounts with claims on this operator's items, and only those claims (section 5.5:
    a flag belongs to the person, but a supervisor sees just their own operator's side)."""
    rows = await session.execute(
        select(PublicAccount.id, PublicAccount.email, Claim, FoundItem.reference_code)
        .join(
            Claim,
            or_(
                Claim.claimant_id == PublicAccount.id,
                Claim.walk_in_public_account_id == PublicAccount.id,
            ),
        )
        .join(FoundItem, FoundItem.id == Claim.found_item_id)
        .where(PublicAccount.is_flagged_for_review, on_shelf)
        .order_by(PublicAccount.email, Claim.created_at.desc())
    )
    accounts: dict[uuid.UUID, dict[str, Any]] = {}
    for account_id, email, claim, ref in rows:
        account = accounts.setdefault(
            account_id, {"id": account_id, "email": mask_email(email), "claims": []}
        )
        account["claims"].append(
            {
                "id": claim.id,
                "claim_code": show_code(claim.claim_code),
                "status": claim.status,
                "reference_code": ref,
                "assisted": claim.assisted_by_staff_id is not None,
                "closed_at": claim.closed_at,
            }
        )
    return list(accounts.values())


async def _assisted_by_item(
    session: AsyncSession, on_shelf: ColumnElement[bool]
) -> list[dict[str, Any]]:
    """Items with two or more walk-in claims: one way round the online limits (flow 6.4)."""
    claims = func.count(Claim.id)
    rows = await session.execute(
        select(FoundItem.reference_code, FoundItem.public_summary, claims)
        .join(Claim, Claim.found_item_id == FoundItem.id)
        .where(on_shelf, Claim.assisted_by_staff_id.is_not(None))
        .group_by(FoundItem.id)
        .having(claims >= 2)
        .order_by(claims.desc())
    )
    return [{"reference_code": r, "summary": s, "claims": n} for r, s, n in rows]


async def _assisted_by_staff(session: AsyncSession) -> list[dict[str, Any]]:
    claims = func.count(Claim.id)
    rows = await session.execute(
        select(StaffAccount.username, claims)
        .join(Claim, Claim.assisted_by_staff_id == StaffAccount.id)
        .group_by(StaffAccount.id)
        .order_by(claims.desc())
    )
    return [{"username": u, "claims": n} for u, n in rows]


async def _assisted_by_account(
    session: AsyncSession, on_shelf: ColumnElement[bool]
) -> list[dict[str, Any]]:
    """Walk-in claims per account recorded by a counter code."""
    claims = func.count(Claim.id)
    rows = await session.execute(
        select(PublicAccount.id, PublicAccount.email, claims)
        .join(Claim, Claim.walk_in_public_account_id == PublicAccount.id)
        .join(FoundItem, FoundItem.id == Claim.found_item_id)
        .where(on_shelf)
        .group_by(PublicAccount.id)
        .order_by(claims.desc())
    )
    return [{"id": i, "email": mask_email(e), "claims": n} for i, e, n in rows]


async def _views(
    session: AsyncSession, on_shelf: ColumnElement[bool], now: datetime
) -> list[dict[str, Any]]:
    """Photo and hidden-detail views outside any claim, per staff member per IST day. Draft review
    views are left out: reviewing a draft shows its hidden details by design."""
    day = func.date(func.timezone("Asia/Kolkata", AccessEvent.created_at))
    views = func.count(AccessEvent.id)
    rows = await session.execute(
        select(StaffAccount.username, day, views)
        .join(StaffAccount, StaffAccount.id == AccessEvent.staff_account_id)
        .join(FoundItem, FoundItem.id == AccessEvent.found_item_id)
        .where(
            on_shelf,
            AccessEvent.claim_id.is_(None),
            AccessEvent.action.in_(("viewed_photo", "viewed_hidden_details")),
            AccessEvent.created_at > now - timedelta(days=VIEWS_DAYS),
        )
        .group_by(StaffAccount.username, day)
        .order_by(day.desc(), views.desc())
    )
    return [{"username": u, "day": d, "views": n} for u, d, n in rows]


async def _approvals(
    session: AsyncSession, on_shelf: ColumnElement[bool], now: datetime
) -> list[dict[str, Any]]:
    """Handovers the recommendation didn't back, with the reason staff gave, newest first."""
    rows = await session.execute(
        select(Claim, StaffAccount.username, FoundItem.reference_code)
        .join(StaffAccount, StaffAccount.id == Claim.decided_by_staff_id)
        .join(FoundItem, FoundItem.id == Claim.found_item_id)
        .where(
            on_shelf,
            Claim.status == "approved",
            Claim.system_recommendation.in_(AGAINST_RECOMMENDATION),
            _decided_lately(now),
        )
        .order_by(Claim.closed_at.desc())
    )
    return [
        {
            "claim_id": claim.id,
            "claim_code": show_code(claim.claim_code),
            "reference_code": ref,
            "username": username,
            "recommendation": claim.system_recommendation,
            "decision_reason": claim.decision_reason,
            "decided_at": claim.closed_at,
        }
        for claim, username, ref in rows
    ]


def _decided_lately(now: datetime) -> ColumnElement[bool]:
    return Claim.closed_at > now - timedelta(days=APPROVALS_DAYS)


async def _returns(
    session: AsyncSession, on_shelf: ColumnElement[bool], now: datetime
) -> dict[str, Any]:
    """Items handed back lately, and the median hours from hand-in to handover: one item that sat
    for months would drag an average far from the usual wait."""
    waited = func.extract("epoch", Claim.closed_at - FoundItem.handed_in_at) / 3600
    returned, hours = (
        await session.execute(
            select(func.count(), func.percentile_cont(0.5).within_group(waited))
            .select_from(Claim)
            .join(FoundItem, FoundItem.id == Claim.found_item_id)
            .where(on_shelf, Claim.status == "approved", _decided_lately(now))
        )
    ).one()
    return {"returned": returned, "median_hours": float(hours) if hours is not None else None}


async def _decisions(
    session: AsyncSession, on_shelf: ColumnElement[bool], now: datetime
) -> list[dict[str, Any]]:
    """Claims staff approved and rejected lately, by what the answers recommended. A claim decided
    before its answers were judged has no recommendation."""
    approved = func.count().filter(Claim.status == "approved")
    rejected = func.count().filter(Claim.status == "rejected")
    rows = await session.execute(
        select(Claim.system_recommendation, approved, rejected)
        .join(FoundItem, FoundItem.id == Claim.found_item_id)
        .where(on_shelf, Claim.status.in_(("approved", "rejected")), _decided_lately(now))
        .group_by(Claim.system_recommendation)
        .order_by(Claim.system_recommendation.nulls_last())
    )
    return [{"recommendation": r, "approved": a, "rejected": n} for r, a, n in rows]


async def _reports_by_staff(session: AsyncSession, now: datetime) -> list[dict[str, Any]]:
    """Reports filed for walk-ins lately. They have no limit per person, so a person reads this."""
    reports = func.count(LostReport.id)
    rows = await session.execute(
        select(StaffAccount.username, reports)
        .join(LostReport, LostReport.filed_by_staff_id == StaffAccount.id)
        .where(
            LostReport.created_at > now - timedelta(days=REPORTS_DAYS),
        )
        .group_by(StaffAccount.id)
        .order_by(reports.desc())
    )
    return [{"username": u, "reports": n} for u, n in rows]


async def _alerts(
    session: AsyncSession, on_shelf: ColumnElement[bool], now: datetime
) -> dict[str, int]:
    """Match alerts sent, and how many of them the passenger answered with "This isn't mine"."""
    sent, not_mine = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(MatchCandidate.status == "dismissed_by_reporter"),
            )
            .select_from(Notification)
            .join(MatchCandidate, MatchCandidate.id == Notification.match_candidate_id)
            .join(FoundItem, FoundItem.id == MatchCandidate.found_item_id)
            .where(
                on_shelf,
                Notification.message_template == "match_found",
                Notification.channel == "in_app",  # each message has one row per channel
                Notification.created_at > now - timedelta(days=ALERTS_DAYS),
            )
        )
    ).one()
    return {"sent": sent, "not_mine": not_mine}


async def _failed_emails(session: AsyncSession, now: datetime) -> list[dict[str, Any]]:
    """Emails given up on after the last try, newest first. The passenger still has the message on
    their own page, but may not know to look."""
    rows = await session.execute(
        select(
            Notification,
            PublicAccount.email,
            Claim.claim_code,
            LostReport.report_code,
            FoundItem.reference_code,
        )
        .join(PublicAccount, PublicAccount.id == Notification.public_account_id)
        .outerjoin(Claim, Claim.id == Notification.claim_id)
        .outerjoin(MatchCandidate, MatchCandidate.id == Notification.match_candidate_id)
        .outerjoin(
            LostReport,
            LostReport.id
            == func.coalesce(Notification.lost_report_id, MatchCandidate.lost_report_id),
        )
        .outerjoin(
            FoundItem,
            FoundItem.id == func.coalesce(Claim.found_item_id, MatchCandidate.found_item_id),
        )
        .where(
            Notification.channel == "email",
            Notification.delivery_status == "failed",
            Notification.created_at > now - timedelta(days=ALERTS_DAYS),
        )
        .order_by(Notification.created_at.desc())
        .limit(FAILED_SHOWN)
    )
    return [
        {
            "id": row.id,
            "email": mask_email(email),
            "message": row.message_template,
            "code": show_code(claim_code or report_code),
            "reference_code": ref,
            "error": row.last_error,
            "created_at": row.created_at,
        }
        for row, email, claim_code, report_code, ref in rows
    ]


async def staff_accounts(session: AsyncSession) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(StaffAccount, ServiceCounter.display_name)
        .outerjoin(ServiceCounter, ServiceCounter.id == StaffAccount.service_counter_id)
        .order_by(StaffAccount.is_active.desc(), StaffAccount.username)
    )
    return [
        {
            "id": staff.id,
            "username": staff.username,
            "role": staff.role,
            "counter_name": counter,
            "is_active": staff.is_active,
        }
        for staff, counter in rows
    ]


async def create_counter_staff(
    session: AsyncSession,
    email: str,
    service_counter_id: uuid.UUID,
    password_hash: str,
) -> str | None:
    """Adds a staff account at a counter, with a password they must change, and returns the
    counter's name. None if the email has an account. LookupError if there's no such counter."""
    counter = await session.get(ServiceCounter, service_counter_id)
    if counter is None:
        raise LookupError(service_counter_id)
    # One statement, so two people adding the same email at once can't both pass a check first.
    created = await session.scalar(
        insert(StaffAccount)
        .values(
            username=email,
            password_hash=password_hash,
            must_change_password=True,
            role="counter_staff",
            transit_operator_id=counter.transit_operator_id,
            service_counter_id=counter.id,
        )
        .on_conflict_do_nothing(index_elements=[StaffAccount.username])
        .returning(StaffAccount.id)
    )
    return counter.display_name if created else None


async def reset_staff_password(
    session: AsyncSession, staff_id: uuid.UUID, password_hash: str
) -> str | None:
    """Sets a new password, which they must change, on an active counter staff account and returns
    its username. None if there's no such account. The supervisor's password is an env var."""
    return await session.scalar(
        update(StaffAccount)
        .where(
            StaffAccount.id == staff_id,
            StaffAccount.role == "counter_staff",
            StaffAccount.is_active,
        )
        .values(password_hash=password_hash, must_change_password=True)
        .returning(StaffAccount.username)
    )


async def deactivate_staff(
    session: AsyncSession, supervisor: StaffAccount, staff_id: uuid.UUID
) -> bool:
    """Turns off a staff account. False if there's no such account.
    Raises ValueError for the supervisor's own account, so nobody locks themselves out.

    shortcut: the account's Redis sessions stay until they expire (12 hours), but every staff
    request re-checks is_active, so they stop working at once. Delete them too if accounts can
    ever be turned back on.
    """
    if staff_id == supervisor.id:
        raise ValueError("You can't deactivate your own account.")
    staff = await session.scalar(
        select(StaffAccount).where(StaffAccount.id == staff_id).with_for_update()
    )
    if staff is None:
        return False
    staff.is_active = False
    await session.flush()
    return True
