"""Lost reports (CAPSTONE_ARCHITECTURE.md section 5.8 and flow 6.3).

processing -> open -> resolved, withdrawn or expired. Only this module changes a report's status,
always with a conditional update, so a late job can't reopen a report the passenger withdrew.
A report is never edited after it's sent.
"""

import logging
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import exists, func, select, update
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
    TransitOperator,
)
from core.llm import get_chat_model
from core.lostfound.categories import CATEGORIES, DETAIL_KINDS
from core.lostfound.codes import new_code, show_code
from core.lostfound.guards import id_last4
from core.lostfound.hours import IST
from core.lostfound.intake import MAX_ATTEMPTS, TryAgainLater
from core.lostfound.matching import compared_from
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
) -> LostReport:
    """Saves the report as `processing`. The caller queues extract_lost_report after the commit.
    Raises LookupError for an unknown operator."""
    if await session.get(TransitOperator, transit_operator_id) is None:
        raise LookupError(transit_operator_id)
    # One report at a time per account: two sent at once would both see one report too few.
    await session.execute(
        select(PublicAccount.id).where(PublicAccount.id == reporter.id).with_for_update()
    )
    await _check_limits(session, reporter.id)
    report = LostReport(
        reporter_id=reporter.id,
        report_code=await new_code(session, "R", LostReport.report_code),
        transit_operator_id=transit_operator_id,
        original_text=text,
        lost_on=lost_on,
        lost_location=lost_location,
        status="processing",
    )
    session.add(report)
    await session.flush()
    return report


async def _check_limits(session: AsyncSession, reporter_id: uuid.UUID) -> None:
    settings = get_settings()
    mine = LostReport.reporter_id == reporter_id
    active = await session.scalar(select(func.count()).where(mine, LostReport.status.in_(ACTIVE)))
    if (active or 0) >= settings.recovery_max_open_reports:
        raise ReportRefused(
            "open_report_limit",
            f"You already have {active} open reports. Withdraw one you no longer need to send "
            "a new one.",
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


async def renew_report(
    session: AsyncSession, report_id: uuid.UUID, reporter: PublicAccount
) -> None:
    """ "Keep looking": the same number of days again, once, in the last days before it closes.
    Raises LookupError otherwise, and for someone else's report."""
    renewed = await session.scalar(
        update(LostReport)
        .where(
            LostReport.id == report_id,
            LostReport.reporter_id == reporter.id,
            LostReport.status == "open",
            LostReport.renewed_at.is_(None),
            LostReport.expires_at <= func.now() + _warning_days(),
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
    closed = 0
    for report in ending.all():
        data = {"report_code": show_code(report.report_code)}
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


async def withdraw_report(
    session: AsyncSession, report_id: uuid.UUID, reporter: PublicAccount
) -> None:
    """Raises LookupError for someone else's report, or one that has already closed."""
    withdrawn = await session.scalar(
        update(LostReport)
        .where(
            LostReport.id == report_id,
            LostReport.reporter_id == reporter.id,
            LostReport.status.in_(ACTIVE),
        )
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


class _Extracted(BaseModel):
    english_text: str = Field(min_length=1, max_length=2000)
    category_slug: Literal[tuple(CATEGORIES)] | None = None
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


async def _ask_model(text: str) -> _Extracted:
    model = get_chat_model().bind(response_format={"type": "json_object"}, temperature=0)
    prompt = (
        load_prompt("extract_report")
        .replace("{categories}", ", ".join(CATEGORIES))
        .replace("{detail_kinds}", ", ".join(DETAIL_KINDS))
    )
    reply = await model.ainvoke([SystemMessage(prompt), HumanMessage(f"<report>{text}</report>")])
    return _Extracted.model_validate_json(reply.text)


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
