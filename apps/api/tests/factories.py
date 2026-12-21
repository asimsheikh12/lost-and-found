"""Builders for valid rows. Tests change one field to break one rule."""

import uuid

from sqlalchemy import func

from core.db.models import (
    FoundItem,
    LostReport,
    ServiceCounter,
    StaffAccount,
    TransitOperator,
)


async def add(session, row):
    session.add(row)
    await session.flush()
    return row


def operator(name: str = "Delhi Metro Rail Corporation") -> TransitOperator:
    return TransitOperator(name=name, help_contact="155370")


def counter(operator: TransitOperator, short_code: str, **kwargs) -> ServiceCounter:
    return ServiceCounter(
        transit_operator_id=operator.id,
        short_code=short_code,
        display_name=f"{short_code} counter",
        station_name="Rajiv Chowk",
        opening_hours={"mon": [["06:00", "22:00"]]},
        location_note="Next to the ticket window, gate 4",
        phone="011-23417910",
        **kwargs,
    )


def staff(operator: TransitOperator, role: str, service_counter_id=None) -> StaffAccount:
    return StaffAccount(
        username=f"{role}.{service_counter_id}",
        password_hash="not-a-real-hash",
        role=role,
        transit_operator_id=operator.id if role == "counter_staff" else None,
        service_counter_id=service_counter_id,
    )


def draft_item(service_counter: ServiceCounter, **kwargs) -> FoundItem:
    fields = {
        "reference_code": f"LF-TEST-{uuid.uuid4().hex[:8].upper()}",  # real codes are capitals
        "current_service_counter_id": service_counter.id,
        "status": "awaiting_review",
    } | kwargs
    return FoundItem(**fields)


def held_item(service_counter: ServiceCounter, reviewer: StaffAccount, **kwargs) -> FoundItem:
    fields = {
        "status": "held",
        "category_slug": "wallet",
        "colour": "brown",
        "public_summary": "Brown leather wallet",
        "found_location": "Platform 2 bench",
        "reviewed_by_staff_id": reviewer.id,
        "reviewed_at": func.now(),
        "latest_question_set_version": 1,  # claimable: its question set is ready
        "current_question_set_version": 1,
    } | kwargs
    return draft_item(service_counter, **fields)


def open_report(operator: TransitOperator, **kwargs) -> LostReport:
    fields = {
        "report_code": f"RTEST{uuid.uuid4().hex[:8].upper()}",
        "transit_operator_id": operator.id,
        "original_text": "kala bag kho gaya, Rajiv Chowk pe",
        "status": "open",
        "expires_at": func.now(),
    } | kwargs
    return LostReport(**fields)
