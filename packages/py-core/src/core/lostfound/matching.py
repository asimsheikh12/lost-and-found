"""Background matching (CAPSTONE_ARCHITECTURE.md section 8): is this found item someone's lost one?

Hybrid search picks the likely pairs, then the model answers same, maybe or different for each.
The two jobs split the work by date. A report's job looks at items handed in before it was filed
and sees only their public fields. An item's job looks at every open report, and uses the item's
hidden details only for reports filed before the hand-in: otherwise someone could file reports
with guessed details and learn from the alerts which guess is right.

A passenger can easily name the metro for a bag lost at the railway station next to it, so a few
pairs from other networks are checked as well. They're extra: they never push out a likely pair on
the network the report names.

A match only says where to look. It's never evidence in a claim.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import ColumnElement, Date, and_, cast, exists, func, not_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.crypto import decrypt, encrypt
from core.db.models import (
    FoundItem,
    FoundItemHiddenDetail,
    LostReport,
    MatchCandidate,
    ServiceCounter,
    TransitOperator,
)
from core.llm import get_chat_model
from core.lostfound.guards import as_data
from core.lostfound.hours import IST
from core.lostfound.indexing import embed
from core.lostfound.intake import MAX_ATTEMPTS, TryAgainLater
from core.lostfound.messages import tell_reporter
from core.lostfound.search import any_word, first_day, hybrid, searchable
from core.prompts import load_prompt
from core.tracing import private_step

log = logging.getLogger(__name__)

STATUS_FOR_VERDICT = {
    "same": "released_to_reporter",
    "maybe": "awaiting_staff_check",
    "different": "ruled_out_by_model",
}


class _Check(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    verdict: Literal["same", "maybe", "different"]


@dataclass
class _Pair:
    item: FoundItem
    report: LostReport
    score: float
    hidden_details: str = ""
    networks: tuple[str, str] | None = None  # where the item is, and the one on the report


def _best(own: dict[uuid.UUID, float], others: dict[uuid.UUID, float]) -> dict[uuid.UUID, float]:
    """The likeliest on the report's network, then a few from the other networks."""

    def top(scores: dict[uuid.UUID, float], n: int) -> list[tuple[uuid.UUID, float]]:
        return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)[:n]

    settings = get_settings()
    return dict(
        top(own, settings.recovery_match_check_top_n)
        + top(others, settings.recovery_match_check_other_networks_n)
    )


async def match_found_item(session: AsyncSession, item_id: uuid.UUID) -> None:
    """Checks an indexed item against the open reports. Raises TryAgainLater after a failed model
    call with attempts left."""
    item = await session.scalar(select(FoundItem).where(FoundItem.id == item_id, searchable()))
    if item is None:
        return
    details = await session.scalars(
        select(FoundItemHiddenDetail.value_encrypted).where(
            FoundItemHiddenDetail.found_item_id == item_id,
            FoundItemHiddenDetail.removed_at.is_(None),
            FoundItemHiddenDetail.value_encrypted.is_not(None),
        )
    )
    hidden = "; ".join(decrypt(value) for value in details if value)
    own_network = LostReport.transit_operator_id == (
        select(ServiceCounter.transit_operator_id)
        .where(ServiceCounter.id == item.current_service_counter_id)
        .scalar_subquery()
    )
    filed_on = cast(func.timezone(str(IST), LostReport.created_at), Date)
    latest_loss = item.handed_in_at.astimezone(IST).date() + timedelta(
        days=get_settings().recovery_match_days_before_lost
    )
    could_match = and_(
        LostReport.status == "open",
        func.coalesce(LostReport.lost_on, filed_on) <= latest_loss,
        ~exists().where(
            MatchCandidate.found_item_id == item_id, MatchCandidate.lost_report_id == LostReport.id
        ),
    )
    filed_before = LostReport.created_at < item.handed_in_at

    async def rank(
        where: ColumnElement[bool], text: str, vector: list[float] | None
    ) -> dict[uuid.UUID, float]:
        return await hybrid(session, LostReport, where, await any_word(session, text), vector)

    full_text = f"{item.public_text} {hidden}"
    full_vector = await embed(full_text)
    with_details: set[uuid.UUID] = set()
    likely = []
    for network in (own_network, not_(own_network)):
        before = await rank(and_(could_match, network, filed_before), full_text, full_vector)
        after = await rank(
            and_(could_match, network, not_(filed_before)), item.public_text, item.public_embedding
        )
        with_details |= before.keys()
        likely.append(before | after)
    best = _best(*likely)
    reports = {
        r.id: r for r in await session.scalars(select(LostReport).where(LostReport.id.in_(best)))
    }
    pairs = [
        _Pair(item, reports[i], score, hidden if i in with_details else "")
        for i, score in best.items()
    ]
    await _check(session, item, pairs)


def compared_from(report: LostReport) -> datetime:
    """The start of the first day whose items are compared with a report. The date lost is only a
    best guess, and the day it was filed stands in when there is none."""
    lost_on = report.lost_on or report.created_at.astimezone(IST).date()
    return first_day(lost_on)


async def match_lost_report(session: AsyncSession, report_id: uuid.UUID) -> None:
    """Checks an indexed report against items handed in before it was filed, public fields only.
    Later items have their own job. Raises TryAgainLater after a failed model call with
    attempts left."""
    report = await session.scalar(
        select(LostReport).where(LostReport.id == report_id, LostReport.status == "open")
    )
    if report is None:
        return
    best = await likely_items(session, report)
    items = {
        i.id: i for i in await session.scalars(select(FoundItem).where(FoundItem.id.in_(best)))
    }
    await _check(session, report, [_Pair(items[i], report, s) for i, s in best.items()])


async def likely_items(session: AsyncSession, report: LostReport) -> dict[uuid.UUID, float]:
    """The items an indexed report is checked against: the best on its own network first, then a
    few from the others. evals/lostfound/run.py measures how often the right one is near the top."""
    could_match = and_(
        searchable(),
        FoundItem.handed_in_at >= compared_from(report),
        FoundItem.handed_in_at <= report.created_at,
        ~exists().where(
            MatchCandidate.lost_report_id == report.id, MatchCandidate.found_item_id == FoundItem.id
        ),
    )
    query = await any_word(session, report.search_text or "")
    own_network = FoundItem.current_service_counter_id.in_(
        select(ServiceCounter.id).where(
            ServiceCounter.transit_operator_id == report.transit_operator_id
        )
    )
    own, others = [
        await hybrid(session, FoundItem, and_(could_match, network), query, report.embedding)
        for network in (own_network, not_(own_network))
    ]
    return _best(own, others)


async def _networks(session: AsyncSession, pair: _Pair) -> tuple[str, str]:
    counter = await session.get_one(ServiceCounter, pair.item.current_service_counter_id)
    has_it = await session.get_one(TransitOperator, counter.transit_operator_id)
    named = await session.get_one(TransitOperator, pair.report.transit_operator_id)
    return has_it.name, named.name


async def _ask_model(pair: _Pair) -> _Check:
    """One pair per call, so text in one report can't sway the verdict on another."""
    model = get_chat_model().bind(response_format={"type": "json_object"}, temperature=0)
    item, report = pair.item, pair.report
    lines = [
        f"Found item: {item.public_text}",
        f"Handed in: {item.handed_in_at.astimezone(IST):%d %B %Y}",
    ]
    if pair.networks:
        lines.append("Network that has it: {}\nNetwork on the report: {}".format(*pair.networks))
    if pair.hidden_details:
        lines.append(f"Details only staff know: {pair.hidden_details}")
    lines += [
        f"Lost report: {as_data('report', report.search_text or '')}",
        f"Lost on: {f'{report.lost_on:%d %B %Y}' if report.lost_on else 'not given'}",
    ]
    with private_step(
        "check-match", "generation", item_id=str(item.id), report_id=str(report.id)
    ) as record:
        reply = await model.ainvoke(
            [SystemMessage(load_prompt("match_check")), HumanMessage("\n".join(lines))]
        )
        record(reply)
        return _Check.model_validate_json(reply.text)


async def _check(
    session: AsyncSession, subject: FoundItem | LostReport, pairs: list[_Pair]
) -> None:
    """Asks the model about each pair and saves the answers. An unusable answer skips that pair; a
    failed call stops the run, since the next would fail too. The retry asks only about pairs with
    no answer, and after the last attempt those go to staff with no verdict. A failed check never
    tells the reporter anything."""
    rows = []
    unanswered: list[_Pair] = []
    failure: Exception | None = None
    for position, pair in enumerate(pairs):
        pair.networks = await _networks(session, pair)
        try:
            answer = await _ask_model(pair)
        except Exception as e:  # unusable answer, timeout, rate limit
            log.warning("match check failed for %s: %s", subject.id, type(e).__name__)  # no content
            failure = e
            if isinstance(e, ValidationError):
                unanswered.append(pair)
                continue
            unanswered += pairs[position:]
            break
        rows.append(
            _row(pair, STATUS_FOR_VERDICT[answer.verdict], answer.verdict, encrypt(answer.reason))
        )
    attempts = subject.match_failed_attempts + (failure is not None)
    retry = failure is not None and attempts < MAX_ATTEMPTS
    if failure and not retry:
        rows += [_row(pair, "awaiting_staff_check", None, None) for pair in unanswered]
    await _save(session, rows)
    # Only after the save, which takes its locks in a fixed order.
    subject.match_failed_attempts = attempts
    if not retry:
        subject.matched_at = func.now()
    await session.commit()
    if retry:
        raise TryAgainLater(60 * attempts) from failure


def _row(pair: _Pair, status: str, verdict: str | None, reason: bytes | None) -> dict:
    return {
        "found_item_id": pair.item.id,
        "lost_report_id": pair.report.id,
        "fused_score": pair.score,
        "model_verdict": verdict,
        "model_reason_encrypted": reason,
        "status": status,
    }


async def _save(session: AsyncSession, rows: list[dict]) -> None:
    """Writes the pairs whose item and report are both still live. Both are locked first, so one
    that's closing can't be left with an open pair. Items always come before reports, so two jobs
    wait for each other instead of deadlocking."""
    items = await session.scalars(
        select(FoundItem.id)
        .where(FoundItem.id.in_({r["found_item_id"] for r in rows}), searchable())
        .order_by(FoundItem.reference_code)
        .with_for_update()
    )
    live_items = set(items)
    reports = await session.scalars(
        select(LostReport.id)
        .where(LostReport.id.in_({r["lost_report_id"] for r in rows}), LostReport.status == "open")
        .order_by(LostReport.id)
        .with_for_update()
    )
    live_reports = set(reports)
    rows = [
        r for r in rows if r["found_item_id"] in live_items and r["lost_report_id"] in live_reports
    ]
    if rows:  # the two jobs can reach the same pair; the first one wins
        saved = await session.execute(
            insert(MatchCandidate)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["found_item_id", "lost_report_id"])
            .returning(MatchCandidate.id, MatchCandidate.status)
        )
        for candidate_id, status in saved.all():
            if status == "released_to_reporter":
                await tell_reporter(session, candidate_id)
