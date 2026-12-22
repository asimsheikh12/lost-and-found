"""Who hears what when a match, a claim or an item changes (CAPSTONE_ARCHITECTURE.md section
5.11). The wording is in core/notify/alerts.py.

Each function reads the rows as they are now, so flush the change first. Only accounts get
messages: an assisted claim has no claimant, and a walk-in's report may have no reporter.
"""

import uuid
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from core.db.models import (
    OPEN_CLAIM_STATUSES,
    Claim,
    FoundItem,
    FoundItemCustodyEvent,
    LostReport,
    MatchCandidate,
    ServiceCounter,
    TransitOperator,
)
from core.lostfound.codes import show_code
from core.lostfound.search import collect_at
from core.notify.alerts import notify


async def tell_reporter(session: AsyncSession, candidate_id: uuid.UUID) -> None:
    """The match_found alert for a pair that was just released. A walk-in's report has no
    reporter to tell: staff see the match when they look up its code."""
    row = (
        await session.execute(
            select(LostReport, FoundItem, ServiceCounter.display_name, TransitOperator.name)
            .join(MatchCandidate, MatchCandidate.lost_report_id == LostReport.id)
            .join(FoundItem, FoundItem.id == MatchCandidate.found_item_id)
            .join(ServiceCounter, ServiceCounter.id == collect_at)
            .join(TransitOperator, TransitOperator.id == ServiceCounter.transit_operator_id)
            .where(MatchCandidate.id == candidate_id)
        )
    ).one()
    report, item, counter_name, operator_name = row
    if report.reporter_id is None:
        return
    await notify(
        session,
        report.reporter_id,
        "match_found",
        {
            "report_code": show_code(report.report_code),
            "reference_code": item.reference_code,
            "summary": item.public_summary,
            "counter_name": counter_name,
            "operator_name": operator_name,
        },
        dedupe_key=f"match_found:{candidate_id}",
        match_candidate_id=candidate_id,
    )


def collected_at_counter() -> ColumnElement[bool]:
    """For a closed online claim: the same person collected the item through a staff-assisted
    claim, which recorded their account."""
    handover = aliased(Claim)
    return (
        select(handover.id)
        .where(
            handover.found_item_id == Claim.found_item_id,
            handover.status == "approved",
            handover.walk_in_public_account_id == Claim.claimant_id,
        )
        .exists()
    )


def why_closed(item_status: str, collected: bool) -> str:
    """The reason behind closed_item_unavailable."""
    if item_status == "returned_to_owner":
        return "collected_at_counter" if collected else "returned"
    return {"disposed": "disposed", "voided": "voided_duplicate"}[item_status]


async def claim_changed(session: AsyncSession, claim_id: uuid.UUID) -> None:
    """The claim_update for a claim's new status. It never says how the answers were judged."""
    survivor = aliased(FoundItem)
    row = (
        await session.execute(
            select(
                Claim.claimant_id,
                Claim.claim_code,
                Claim.status,
                Claim.rejection_reason_code,
                Claim.nominated_collector_name.is_not(None).label("collected_by_other"),
                FoundItem.status.label("item_status"),
                FoundItem.public_summary,
                FoundItem.disposal_method,
                FoundItem.missing_from_shelf_at,
                survivor.reference_code.label("same_item"),
                ServiceCounter.display_name,
                TransitOperator.help_contact,
                collected_at_counter().label("collected"),
            )
            .join(FoundItem, FoundItem.id == Claim.found_item_id)
            .join(ServiceCounter, ServiceCounter.id == collect_at)
            .join(TransitOperator, TransitOperator.id == ServiceCounter.transit_operator_id)
            .outerjoin(survivor, survivor.id == FoundItem.duplicate_of_found_item_id)
            .where(Claim.id == claim_id)
        )
    ).one()
    if row.claimant_id is None:
        return
    data: dict[str, Any] = {
        "claim_id": str(claim_id),
        "claim_code": show_code(row.claim_code),
        "status": row.status,
        "summary": row.public_summary,
        "counter_name": row.display_name,
        "help_contact": row.help_contact,
    }
    if row.status == "awaiting_staff_decision":
        data["item_is"] = (
            "in_transit"
            if row.item_status == "in_transit"
            else "missing"
            if row.missing_from_shelf_at
            else "on_shelf"
        )
    elif row.status == "approved":
        data["collected_by_other"] = row.collected_by_other
    elif row.status == "rejected":
        data["rejection_reason_code"] = row.rejection_reason_code
    elif row.status == "closed_item_unavailable":
        data["reason"] = why_closed(row.item_status, row.collected)
        data["disposal_method"] = row.disposal_method
        data["same_item"] = row.same_item
    await notify(
        session,
        row.claimant_id,
        "claim_update",
        data,
        dedupe_key=f"claim_update:{claim_id}:{row.status}",
        claim_id=claim_id,
    )


async def item_left(
    session: AsyncSession,
    item: FoundItem,
    closed_claims: list[uuid.UUID],
    closed_matches: list[uuid.UUID],
) -> None:
    """Tells the claimants whose claims just closed, and the alerted reporters whose matches did.
    A reporter who claimed or collected the item already hears it about their claim."""
    for claim_id in closed_claims:
        await claim_changed(session, claim_id)
    told = set(
        await session.scalars(
            select(func.coalesce(Claim.claimant_id, Claim.walk_in_public_account_id)).where(
                Claim.id.in_(closed_claims)
                | ((Claim.found_item_id == item.id) & (Claim.status == "approved"))
            )
        )
    )
    rows = await session.execute(
        select(
            MatchCandidate.id,
            LostReport.reporter_id,
            LostReport.report_code,
            TransitOperator.help_contact,
        )
        .join(LostReport, LostReport.id == MatchCandidate.lost_report_id)
        # the network that had the item, which the report may not name
        .join(ServiceCounter, ServiceCounter.id == item.current_service_counter_id)
        .join(TransitOperator, TransitOperator.id == ServiceCounter.transit_operator_id)
        .where(MatchCandidate.id.in_(closed_matches), LostReport.reporter_id.is_not(None))
    )
    for candidate_id, reporter_id, report_code, help_contact in rows.all():
        assert reporter_id is not None  # the query skips reports whose account is deleted
        if reporter_id in told:
            continue
        await notify(
            session,
            reporter_id,
            "match_closed",
            {
                "report_code": show_code(report_code),
                "reference_code": item.reference_code,
                "summary": item.public_summary,
                "help_contact": help_contact,
            },
            dedupe_key=f"match_closed:{candidate_id}",
            match_candidate_id=candidate_id,
        )


async def item_changed_place(
    session: AsyncSession,
    item: FoundItem,
    event: FoundItemCustodyEvent,
    *,
    claimants: str,
    reporters: str,
) -> None:
    """`claimants` and `reporters` are the message each gets: item_moved or item_ready. Only
    claimants who have answered can be ready to collect. One message per person: someone told
    about their claim isn't told again about their report."""
    counter = await session.get_one(
        ServiceCounter, item.destination_service_counter_id or item.current_service_counter_id
    )
    place = {
        "summary": item.public_summary,
        "counter_name": counter.display_name,
        "location_note": counter.location_note,
        "in_transit": item.status == "in_transit",
    }
    statuses = OPEN_CLAIM_STATUSES if claimants == "item_moved" else ("awaiting_staff_decision",)
    claims = await session.execute(
        select(Claim.id, Claim.claimant_id, Claim.claim_code).where(
            Claim.found_item_id == item.id,
            Claim.claimant_id.is_not(None),
            Claim.status.in_(statuses),
        )
    )
    told = set()
    for claim_id, claimant_id, claim_code in claims.all():
        assert claimant_id is not None  # the query skips claims whose account is deleted
        told.add(claimant_id)
        await notify(
            session,
            claimant_id,
            claimants,
            place | {"claim_id": str(claim_id), "claim_code": show_code(claim_code)},
            dedupe_key=f"{claimants}:claim:{claim_id}:{event.id}",
            claim_id=claim_id,
        )
    matches = await session.execute(
        select(MatchCandidate.id, LostReport.reporter_id)
        .join(LostReport, LostReport.id == MatchCandidate.lost_report_id)
        .where(
            MatchCandidate.found_item_id == item.id,
            MatchCandidate.status == "released_to_reporter",
            LostReport.reporter_id.is_not(None),
        )
    )
    for candidate_id, reporter_id in matches.all():
        assert reporter_id is not None  # the query skips reports whose account is deleted
        if reporter_id in told:
            continue
        told.add(reporter_id)
        await notify(
            session,
            reporter_id,
            reporters,
            place | {"reference_code": item.reference_code},
            dedupe_key=f"{reporters}:match:{candidate_id}:{event.id}",
            match_candidate_id=candidate_id,
        )
