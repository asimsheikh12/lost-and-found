"""Lost reports (CAPSTONE_ARCHITECTURE.md section 5.8 and flow 6.3).

processing -> open -> resolved, withdrawn or expired. Only this module changes a report's status,
always with a conditional update, so a late job can't reopen a report the passenger withdrew.
A report is never edited after it's sent.
"""

import logging
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import ColumnElement, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import ScalarSelect

from core.config import get_settings
from core.db.models import (
    OPEN_CLAIM_STATUSES,
    OPEN_MATCH_STATUSES,
    Claim,
    FoundItem,
    LostReport,
    MatchCandidate,
    PublicAccount,
    ServiceCounter,
    StaffAccount,
    TransitOperator,
)
from core.llm import get_chat_model
from core.lostfound.categories import CATEGORIES, DETAIL_KINDS, CategorySlug
from core.lostfound.codes import mask_email, new_code, normalize_code, show_code
from core.lostfound.guards import as_data, id_last4
from core.lostfound.hours import IST
from core.lostfound.intake import MAX_ATTEMPTS, TryAgainLater
from core.lostfound.matching import compared_from
from core.lostfound.messages import tell_reporter
from core.lostfound.search import summary, with_counters
from core.lostfound.transfers import is_overdue
from core.notify.alerts import notify
from core.prompts import load_prompt

log = logging.getLogger(__name__)

# A report still being read counts too, so a quick burst can't get past the limit.
ACTIVE = ("processing", "open")


class ReportRefused(Exception):
    """A typed refusal the form explains: `code` is stable, `message` is for people."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


async def file_report(
    session: AsyncSession,
    reporter: PublicAccount,
    *,
    transit_operator_id: uuid.UUID,
    text: str,
    lost_on: date,
    lost_location: str | None,
    draft: "ExtractedReport | None" = None,
) -> LostReport:
    """Saves the report as `processing`, and the caller queues extract_lost_report after the
    commit. With the assistant's `draft` of this same text there's nothing left to read: the
    report is `open`, and the caller queues index_and_match_lost_report. Raises LookupError for
    an unknown operator."""
    if await session.get(TransitOperator, transit_operator_id) is None:
        raise LookupError(transit_operator_id)
    await _check_limits(session, reporter.id)
    report = await _save_report(
        session,
        reporter_id=reporter.id,
        transit_operator_id=transit_operator_id,
        original_text=text,
        lost_on=lost_on,
        lost_location=lost_location,
    )
    # Words only: a browser's form changes line breaks. If they edited the text, the draft's
    # fields may no longer be true, so the report is read again.
    if draft and (draft.english_text or "").split() == text.split():
        await _open_as_read(session, report, draft)
        await session.refresh(report)
    return report


async def file_walk_in_report(
    session: AsyncSession,
    staff: StaffAccount,
    *,
    transit_operator_id: uuid.UUID | None = None,
    text: str,
    lost_on: date,
    lost_location: str | None,
) -> LostReport:
    """A report staff type for someone at the counter, on the staff member's own operator. A
    supervisor has none, so they name it: LookupError if they don't. It has no account, so no
    limits apply: the supervisor page counts them per staff member. The caller queues
    extract_lost_report after the commit."""
    operator_id = staff.transit_operator_id or transit_operator_id
    if operator_id is None or await session.get(TransitOperator, operator_id) is None:
        raise LookupError(operator_id)
    return await _save_report(
        session,
        filed_by_staff_id=staff.id,
        transit_operator_id=operator_id,
        original_text=text,
        lost_on=lost_on,
        lost_location=lost_location,
    )


async def _save_report(session: AsyncSession, **fields: Any) -> LostReport:
    code = await new_code(session, "R", LostReport.report_code)
    report = LostReport(report_code=code, status="processing", **fields)
    session.add(report)
    await session.flush()
    return report


async def _check_limits(session: AsyncSession, reporter_id: uuid.UUID) -> None:
    settings = get_settings()
    # One report at a time per account: two sent at once would both see one report too few.
    # key_share lets messages to the account through, so a job sending them can't deadlock with us.
    await session.execute(
        select(PublicAccount.id)
        .where(PublicAccount.id == reporter_id)
        .with_for_update(key_share=True)
    )
    mine = LostReport.reporter_id == reporter_id
    codes = await session.scalars(
        select(LostReport.report_code)
        .where(mine, LostReport.status.in_(ACTIVE))
        .order_by(LostReport.created_at)
    )
    active = [show_code(code) for code in codes]
    if len(active) >= settings.recovery_max_open_reports:
        raise ReportRefused(
            "open_report_limit",
            f"You already have {len(active)} open reports: {', '.join(active)}. Withdraw one you "
            "no longer need to add another.",
        )
    # Withdrawn and expired reports count here, so withdrawing can't be used to keep guessing.
    # The newest reports up to the limit: when the oldest of them is a week old, there's room.
    blocking = await session.scalar(
        select(LostReport.created_at)
        .where(mine, LostReport.created_at > func.now() - timedelta(days=7))
        .order_by(LostReport.created_at.desc())
        .offset(settings.recovery_max_new_reports_7_days - 1)
        .limit(1)
    )
    if blocking is not None:
        again = (blocking + timedelta(days=7)).astimezone(IST)
        raise ReportRefused(
            "new_report_limit",
            f"You've sent {settings.recovery_max_new_reports_7_days} reports in 7 days. You can "
            f"send another after {again:%-d %B, %-I:%M %p}.",
        )


async def reports_of(
    session: AsyncSession, reporter: PublicAccount, now: datetime
) -> list[dict[str, Any]]:
    """The passenger's reports for /me, newest first."""
    rows = await session.execute(
        select(LostReport, TransitOperator.name)
        .join(TransitOperator, TransitOperator.id == LostReport.transit_operator_id)
        .where(LostReport.reporter_id == reporter.id)
        .order_by(LostReport.created_at.desc())
    )
    return [
        {
            "id": report.id,
            "report_code": show_code(report.report_code),
            "status": report.status,
            "text": report.original_text,
            "operator_name": operator_name,
            "lost_on": report.lost_on,
            "filed_at": report.created_at,
            "expires_at": report.expires_at,
            "can_renew": _can_renew(report, now),
            "checks": await _checks(session, report) if report.status == "open" else None,
            "next_steps": CATEGORIES[report.category_slug or "other"].next_steps
            if report.status in ("open", "expired")
            else (),
        }
        for report, operator_name in rows.all()
    ]


async def _checks(session: AsyncSession, report: LostReport) -> dict[str, Any]:
    """What has come in since the item was lost, and when the report was last compared. An item
    that arrives or is edited later is compared by its own job, so those times count too."""
    since = compared_from(report)
    items, counters, later_check = (
        await session.execute(
            select(
                func.count(),
                func.count(FoundItem.current_service_counter_id.distinct()),
                func.max(FoundItem.matched_at).filter(FoundItem.matched_at > report.created_at),
            )
            .join(ServiceCounter, ServiceCounter.id == FoundItem.current_service_counter_id)
            .where(
                ServiceCounter.transit_operator_id == report.transit_operator_id,
                FoundItem.reviewed_at.is_not(None),
                FoundItem.handed_in_at >= since,
            )
        )
    ).one()
    times = [t for t in (report.matched_at, later_check) if t]
    return {
        "items": items,
        "counters": counters,
        "since": since,
        "last_checked_at": max(times, default=None),
    }


def _can_renew(report: LostReport, now: datetime) -> bool:
    return (
        report.status == "open"
        and report.renewed_at is None
        and report.expires_at is not None
        and report.expires_at <= now + _warning_days()
    )


def _warning_days() -> timedelta:
    return timedelta(days=get_settings().recovery_report_expiry_warning_days)


def _days_open(operator_id: Any) -> ScalarSelect[int]:
    return (
        select(TransitOperator.lost_report_expires_after_days)
        .where(TransitOperator.id == operator_id)
        .scalar_subquery()
    )


def sent_by(reporter: PublicAccount) -> ColumnElement[bool]:
    return LostReport.reporter_id == reporter.id


def about_to_close() -> ColumnElement[bool]:
    return LostReport.expires_at <= func.now() + _warning_days()


async def renew_report(
    session: AsyncSession, report_id: uuid.UUID, allowed: ColumnElement[bool]
) -> None:
    """ "Keep looking": the same number of days again, once per report. A passenger can do it when
    it's about_to_close. Staff can at any time, since a walk-in gets no warning. Raises LookupError
    when `allowed` or these rules say no."""
    renewed = await session.scalar(
        update(LostReport)
        .where(
            LostReport.id == report_id,
            allowed,
            LostReport.status == "open",
            LostReport.renewed_at.is_(None),
        )
        .values(
            renewed_at=func.now(),
            expires_at=LostReport.expires_at
            + func.make_interval(0, 0, 0, _days_open(LostReport.transit_operator_id)),
        )
        .returning(LostReport.id)
    )
    if renewed is None:
        raise LookupError(report_id)


async def expire_lost_reports(session: AsyncSession) -> int:
    """Sends a warning a few days before a report's closing date and closes it once that date has
    passed. Returns the number closed. An open claim keeps its report open past the date: the item
    may be at the counter."""
    waiting = exists().where(
        Claim.lost_report_id == LostReport.id, Claim.status.in_(OPEN_CLAIM_STATUSES)
    )
    ending = await session.scalars(
        select(LostReport)
        .where(
            LostReport.status == "open",
            LostReport.expires_at <= func.now() + _warning_days(),
            (LostReport.expires_at > func.now()) | ~waiting,
        )
        .order_by(LostReport.id)  # the order matching locks them in, so the two can't deadlock
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    now = await session.scalar(select(func.now()))
    assert now is not None
    closed = 0
    for report in ending.all():
        assert report.expires_at is not None  # the query only returns reports with an end date
        data: dict[str, Any] = {"report_code": show_code(report.report_code)}
        if report.expires_at > now:
            template, key = "report_expiring", f"{report.id}:{report.expires_at.timestamp():.0f}"
            data |= {
                "filed_on": _day(report.created_at),
                "closes_on": _day(report.expires_at),
                "can_renew": report.renewed_at is None,
            }
        else:
            template, key = "report_expired", str(report.id)
            data["category_slug"] = report.category_slug
            report.status, report.closed_at = "expired", now
            await session.flush()
            await _close_matches(session, report.id)
            closed += 1
        if report.reporter_id:  # a walk-in's report may have no account to tell
            await notify(
                session,
                report.reporter_id,
                template,
                data,
                dedupe_key=f"{template}:{key}",
                lost_report_id=report.id,
            )
    return closed


def _day(at: datetime) -> str:
    return f"{at.astimezone(IST):%-d %B}"


def staff_filed(staff: StaffAccount) -> ColumnElement[bool]:
    """The reports staff can act on: filed for a walk-in, at any counter of their operator. A
    report a passenger sent themselves is theirs to manage."""
    return LostReport.filed_by_staff_id.is_not(None) & (
        staff.covers(LostReport.transit_operator_id)
    )


async def staff_report(
    session: AsyncSession, typed: str, staff: StaffAccount, now: datetime
) -> dict[str, Any] | None:
    """A report of the staff member's operator by its code, however it's typed, with the items it
    was matched with that are still here. None for another operator's code."""
    row = (
        await session.execute(
            select(LostReport, TransitOperator, ServiceCounter, PublicAccount.email)
            .join(TransitOperator, TransitOperator.id == LostReport.transit_operator_id)
            .outerjoin(StaffAccount, StaffAccount.id == LostReport.filed_by_staff_id)
            .outerjoin(ServiceCounter, ServiceCounter.id == StaffAccount.service_counter_id)
            .outerjoin(PublicAccount, PublicAccount.id == LostReport.reporter_id)
            .where(
                LostReport.report_code == normalize_code(typed),
                staff.covers(LostReport.transit_operator_id),
            )
        )
    ).first()
    if row is None:
        return None
    report, operator, filed_at_counter, email = row
    matches = await session.execute(
        with_counters()
        .join(MatchCandidate, MatchCandidate.found_item_id == FoundItem.id)
        .where(
            MatchCandidate.lost_report_id == report.id,
            MatchCandidate.status == "released_to_reporter",
        )
        .order_by(MatchCandidate.fused_score.desc())
    )
    by_staff = report.filed_by_staff_id is not None
    days = timedelta(days=operator.lost_report_expires_after_days)
    return {
        "id": report.id,
        "report_code": show_code(report.report_code),
        "status": report.status,
        "text": report.original_text,
        "lost_on": report.lost_on,
        "lost_location": report.lost_location,
        "filed_at": report.created_at,
        "closes_at": report.expires_at or report.created_at + days,  # not set until it's read
        "filed_by_staff": by_staff,
        "email": mask_email(email) if email else None,
        "can_renew": by_staff and report.status == "open" and report.renewed_at is None,
        "counter_name": filed_at_counter.display_name if filed_at_counter else None,
        "counter_phone": filed_at_counter.phone if filed_at_counter else None,
        "help_contact": operator.help_contact,
        "matches": [
            summary(item, holder, destination, now)
            | {
                "staff_locating": item.missing_from_shelf_at is not None,
                "delayed": is_overdue(item.transfer_sent_at, now),
                "at_my_counter": staff.service_counter_id in (None, (destination or holder).id),
            }
            for item, holder, destination in matches.all()
        ],
    }


async def waiting_for_email(
    session: AsyncSession, report_id: uuid.UUID, staff: StaffAccount
) -> LostReport:
    """A walk-in's active report with no account yet, locked. Raises LookupError otherwise."""
    report = await session.scalar(
        select(LostReport)
        .where(
            LostReport.id == report_id,
            staff_filed(staff),
            LostReport.reporter_id.is_(None),
            LostReport.status.in_(ACTIVE),
        )
        .with_for_update()
    )
    if report is None:
        raise LookupError(report_id)
    return report


async def attach_account(
    session: AsyncSession, report_id: uuid.UUID, staff: StaffAccount, account_id: uuid.UUID
) -> None:
    """The walk-in entered the code sent to their email: the report is theirs from now on, and
    they get the alerts it already earned. The usual report limits apply to the account. Raises
    LookupError or ReportRefused."""
    await _check_limits(session, account_id)
    # Locked, so matching either releases a pair before this and it's told here, or after and
    # it sees the account.
    report = await waiting_for_email(session, report_id, staff)
    report.reporter_id = account_id
    await session.flush()
    released = await session.scalars(
        select(MatchCandidate.id).where(
            MatchCandidate.lost_report_id == report_id,
            MatchCandidate.status == "released_to_reporter",
        )
    )
    for candidate_id in released.all():
        await tell_reporter(session, candidate_id)


async def withdraw_report(
    session: AsyncSession, report_id: uuid.UUID, allowed: ColumnElement[bool]
) -> None:
    """`allowed` says whose report it may be. Raises LookupError for any other report, or one
    that has already closed."""
    withdrawn = await session.scalar(
        update(LostReport)
        .where(LostReport.id == report_id, allowed, LostReport.status.in_(ACTIVE))
        .values(status="withdrawn", closed_at=func.now())
        .returning(LostReport.id)
    )
    if withdrawn is None:
        raise LookupError(report_id)
    await _close_matches(session, report_id)


async def resolve_report(session: AsyncSession, report_id: uuid.UUID, item_id: uuid.UUID) -> None:
    """The item was handed over on a claim for this report. A report that closed in the meantime
    stays as it is. The pair is confirmed even if matching never found it, unless the reporter
    had said "This isn't mine"."""
    resolved = await session.scalar(
        update(LostReport)
        .where(LostReport.id == report_id, LostReport.status == "open")
        .values(status="resolved", closed_at=func.now())
        .returning(LostReport.id)
    )
    if resolved is None:
        return
    await session.execute(
        insert(MatchCandidate)
        .values(found_item_id=item_id, lost_report_id=report_id, status="confirmed_by_claim")
        .on_conflict_do_update(
            index_elements=["found_item_id", "lost_report_id"],
            set_={"status": "confirmed_by_claim"},
            where=MatchCandidate.status != "dismissed_by_reporter",
        )
    )
    await _close_matches(session, report_id)


async def _close_matches(session: AsyncSession, report_id: uuid.UUID) -> None:
    await session.execute(
        update(MatchCandidate)
        .where(
            MatchCandidate.lost_report_id == report_id,
            MatchCandidate.status.in_(OPEN_MATCH_STATUSES),
        )
        .values(status="closed_report_ended")
    )


class ExtractedReport(BaseModel):
    english_text: str = Field(min_length=1, max_length=2000)
    category_slug: CategorySlug | None = None
    colour: str | None = Field(default=None, max_length=50)
    brand: str | None = Field(default=None, max_length=50)
    specific_details: dict[str, str] = Field(default_factory=dict)

    @field_validator("specific_details", mode="before")
    @classmethod
    def _usable_only(cls, value: object) -> dict[str, str]:
        """Models add kinds we don't have and nulls for what wasn't said. Drop those, not the
        whole answer."""
        given = value if isinstance(value, dict) else {}
        return {k: v for k, v in given.items() if k in DETAIL_KINDS and isinstance(v, str) and v}


async def _ask_model(text: str) -> ExtractedReport:
    model = get_chat_model().bind(response_format={"type": "json_object"}, temperature=0)
    prompt = (
        load_prompt("extract_report")
        .replace("{categories}", ", ".join(CATEGORIES))
        .replace("{detail_kinds}", ", ".join(DETAIL_KINDS))
    )
    reply = await model.ainvoke([SystemMessage(prompt), HumanMessage(as_data("report", text))])
    return ExtractedReport.model_validate_json(reply.text)


async def extract_lost_report(session: AsyncSession, report_id: uuid.UUID) -> None:
    """Puts the report into English fields and opens it, ready for index_and_match_lost_report.
    Raises TryAgainLater after a failed model call with attempts left; after the last one the
    report opens with the passenger's own words, which search can still match. Does nothing
    unless the report is `processing`."""
    report = await session.get(LostReport, report_id)
    if report is None or report.status != "processing":
        return
    text = report.original_text or ""
    try:
        found = await _ask_model(text)
    except Exception as e:  # timeout, rate limit, invalid answer
        log.warning("reading report %s failed: %s", report_id, type(e).__name__)  # no content
        attempts = report.extraction_failed_attempts + 1
        if attempts < MAX_ATTEMPTS:
            await session.execute(
                update(LostReport)
                .where(LostReport.id == report_id, LostReport.status == "processing")
                .values(extraction_failed_attempts=attempts)
            )
            await session.commit()
            raise TryAgainLater(60 * attempts) from e
        await _open(
            session, report, {"extraction_failed_attempts": attempts}, [text, report.lost_location]
        )
        return
    await _open_as_read(session, report, found)


async def _open_as_read(session: AsyncSession, report: LostReport, found: ExtractedReport) -> None:
    details = {
        kind: id_last4(value) if kind == "id_number_last4" else value
        for kind, value in found.specific_details.items()
    }
    fields = {
        "english_text": found.english_text,
        "category_slug": found.category_slug,
        "colour": found.colour,
        "brand": found.brand,
        "specific_details": details or None,
    }
    category = (found.category_slug or "").replace("_", " ")
    parts = [category, found.colour, found.brand, report.lost_location, found.english_text]
    await _open(session, report, fields, [*parts, *details.values()])


async def _open(
    session: AsyncSession,
    report: LostReport,
    fields: dict[str, Any],
    search_parts: list[str | None],
) -> None:
    """processing -> open, unless the passenger withdrew it while the model was reading."""
    days = _days_open(report.transit_operator_id)
    await session.execute(
        update(LostReport)
        .where(LostReport.id == report.id, LostReport.status == "processing")
        .values(
            status="open",
            expires_at=func.now() + func.make_interval(0, 0, 0, days),
            search_text=" ".join(p for p in search_parts if p),
            **fields,
        )
    )
