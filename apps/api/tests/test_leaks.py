"""Hidden details never reach a passenger (CAPSTONE_ARCHITECTURE.md section 16).

Every hidden or staff-only field gets a marker word. Then every GET route in the API is opened as
the claimant, as someone else and signed out, and no reply may contain a marker. The routes come
from the API's own list, so a new one is included by itself.
"""

import logging
import re
from datetime import timedelta

import pytest
from sqlalchemy import select, text, update

from app.auth import start_session
from core.crypto import encrypt
from core.db.base import Base
from core.db.models import (
    Claim,
    ClaimAnswer,
    FoundItem,
    FoundItemHiddenDetail,
    FoundItemPhoto,
    MatchCandidate,
    PublicAccount,
    TransitOperator,
)
from core.lostfound.messages import tell_reporter
from tests import factories
from tests.test_staff_claims import APPROVE, REJECT, make_claim, make_item
from tests.test_transfers import act_as

HIDDEN, STAFF_ONLY = "qzhidden", "qzstaff"

# What a passenger may open. A new route that answers them has to be added here on purpose.
PASSENGER_ROUTES = {
    "/health",
    "/search",
    "/service-counters",
    "/items/{reference_code}",
    "/items/{reference_code}/photo",
    "/auth/public/me",
    "/claims/mine",
    "/claims/{claim_id}",
    "/lost-reports/mine",
    "/notifications",
    "/assistant/conversations/{conversation_id}",
}


@pytest.fixture
async def marked(client, db_session, counter_staff):
    """A claimed item that also matches the claimant's report, with markers in every field a
    passenger must not see. Returns the values that fill in the routes' paths."""
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    item.shelf_location = STAFF_ONLY
    item.staff_note_encrypted = encrypt(HIDDEN)
    photo = await factories.add(
        db_session,
        FoundItemPhoto(found_item_id=item.id, storage_key=STAFF_ONLY, upload_sha256=STAFF_ONLY),
    )
    claim = await make_claim(db_session, item, "a@example.com")
    report = await factories.add(
        db_session, factories.open_report(op, reporter_id=claim.claimant_id)
    )
    pair = await factories.add(
        db_session,
        MatchCandidate(
            found_item_id=item.id,
            lost_report_id=report.id,
            status="released_to_reporter",
            model_reason_encrypted=encrypt(HIDDEN),
        ),
    )
    await tell_reporter(db_session, pair.id)
    await db_session.execute(update(FoundItemHiddenDetail).values(value_encrypted=encrypt(HIDDEN)))
    await db_session.execute(update(ClaimAnswer).values(verdict_reason_encrypted=encrypt(HIDDEN)))
    await db_session.commit()
    chat = await client.post("/assistant/conversations")
    return {
        "reference_code": item.reference_code,
        "claim_id": claim.id,
        "photo_id": photo.id,
        "conversation_id": chat.json()["id"],
    }


async def open_everything(client, values):
    """Opens every GET route, checks each reply and returns the routes that answered."""
    opened = set()
    for path, methods in client._transport.app.openapi()["paths"].items():
        if "get" not in methods:
            continue
        url = re.sub(r"{(\w+)}", lambda name: str(values[name[1]]), path)
        for q in ("wallet", HIDDEN):
            reply = await client.get(url, params={"q": q, "code": "CK7Q3MP"})
            shown = reply.text + str(reply.headers)
            assert HIDDEN not in shown and STAFF_ONLY not in shown, path
            if reply.status_code == 200:
                opened.add(path)
            if path == "/search" and q == HIDDEN:
                assert reply.json() == []  # a hidden word finds nothing
    return opened


@pytest.mark.parametrize("ending", ["still open", "approved", "rejected", "disposed"])
async def test_no_route_shows_a_passenger_a_hidden_detail(
    client, db_session, redis, counter_staff, marked, ending, caplog
):
    caplog.set_level(logging.INFO)
    caplog.set_level(logging.WARNING, "httpx")  # the test client logs the addresses it opens
    claim_id, ref = marked["claim_id"], marked["reference_code"]
    claimant = await db_session.scalar(select(Claim.claimant_id).where(Claim.id == claim_id))
    other = (await factories.add(db_session, PublicAccount(email="other@example.com"))).id
    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    boss = await factories.add(db_session, factories.staff(op, "supervisor"))
    await db_session.commit()

    if ending in ("approved", "rejected"):
        body = (APPROVE if ending == "approved" else REJECT) | {"decision_reason": STAFF_ONLY}
        done = await client.post(f"/claims/{claim_id}/decision", json=body)
        assert done.status_code == 204, done.text
    elif ending == "disposed":
        await act_as(client, db_session, redis, boss)
        body = {"reason": STAFF_ONLY, "method": "auction"}
        done = await client.post(f"/found-items/{ref}/dispose", json=body)
        assert done.status_code == 204, done.text

    for who in (claimant, other, None):
        client.cookies.pop("session", None)
        if who:
            account = await db_session.get(PublicAccount, who, populate_existing=True)
            client.cookies["session"] = await start_session(redis, account, timedelta(hours=1))
        opened = await open_everything(client, marked)
        assert opened <= PASSENGER_ROUTES
        if ending == "still open" and who == claimant:
            # So the check above wasn't empty. Staff chose no photo here (see test_public_photo.py).
            assert opened == PASSENGER_ROUTES - {"/items/{reference_code}/photo"}
        assert ("/claims/{claim_id}" in opened) == (who == claimant)

    # Nor in the log, in a message, or readable in a copy of the database.
    assert HIDDEN not in caplog.text and STAFF_ONLY not in caplog.text
    for table in Base.metadata.tables:
        copy = " ".join(await db_session.scalars(text(f"SELECT t::text FROM {table} t")))
        assert HIDDEN not in copy, table
        assert table != "notifications" or (copy and STAFF_ONLY not in copy)


async def test_the_markers_are_really_there(client, db_session, marked):
    """Staff see them, so the test above isn't passing because nothing was planted."""
    view = (await client.get(f"/staff/claims/{marked['claim_id']}")).text
    assert HIDDEN in view and STAFF_ONLY in view
    shelf = select(FoundItem.shelf_location)
    assert await db_session.scalar(shelf) == STAFF_ONLY
