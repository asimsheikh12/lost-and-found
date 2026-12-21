"""How well do lost reports find their item? (CAPSTONE_ARCHITECTURE.md section 18)

    make eval                                real model, 300 demo items
    make eval args="--no-model"              free: the chat model is skipped
    make eval args="--no-model --items 1000" a busier network, where vague reports do worse
    make eval args="--cases 10"              only the first 10 cases

Each of the 40 cases in datasets/assistant_cases.jsonl is a person who lost one demo item: the
vague message they'd start with, and what they know when asked. Every case is filed three times
through the app's own report and matching code, with the same network, date and place:

- form: only the vague message, as someone in a hurry fills in the form
- assistant: the draft from a chat that starts with the vague message. passenger.py answers its
  questions. Needs the model
- everything: all they know, which is the most any assistant could get out of them

With the model, form and everything take up to 3 calls each: read the report, then check the right
item and the best wrong one. The assistant takes 2 checks and 2 or 3 calls per message.

A real run saves each report as it's scored in progress.jsonl, so after a rate limit the same
command carries on from there. Delete that file after changing a prompt or the matching code.

The data is synthetic. Uses its own throwaway database, `<name>_eval`.
"""

import argparse
import asyncio
import json
import os
import tempfile
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import psycopg
from generate import inventory
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from passenger import answer
from psycopg import sql
from sqlalchemy import make_url, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import migrate, seed
from core.config import get_settings
from core.db.models import (
    FoundItem,
    LostReport,
    PublicAccount,
    ServiceCounter,
    StaffAccount,
    TransitOperator,
)
from core.lostfound import assistant, indexing, matching, reports
from core.lostfound.hours import IST
from core.lostfound.intake import MAX_ATTEMPTS, TryAgainLater

HERE = Path(__file__).resolve().parent
CASES = [json.loads(x) for x in (HERE / "datasets/assistant_cases.jsonl").read_text().splitlines()]
INVENTORY = [json.loads(x) for x in (HERE / "datasets/inventory.jsonl").read_text().splitlines()]

PROGRESS = HERE / "progress.jsonl"
LABELS = {
    "form": "Form, vague message",
    "assistant": "Assistant",
    "everything": "Everything they know",
}


def use_throwaway_database() -> None:
    url = make_url(get_settings().database_url)
    name = f"{url.database}_eval"  # always a new name, never the configured database
    server = url.set(drivername="postgresql", database="postgres")
    with psycopg.connect(server.render_as_string(hide_password=False), autocommit=True) as conn:
        db = sql.Identifier(name)
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(db))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(db))
    os.environ["DATABASE_URL"] = url.set(database=name).render_as_string(hide_password=False)
    # Waiting for a rate limit counts as model time. Here only what the chat achieves matters.
    os.environ["RECOVERY_ASSISTANT_TIMEOUT_S"] = "900"
    get_settings.cache_clear()
    migrate.main()


def is_row(item: FoundItem, row: dict) -> bool:
    keys = ("public_summary", "found_location", "shelf_location")
    return f"{item.handed_in_at.astimezone(IST):%H:%M}" == row["time"] and all(
        getattr(item, k) == row[k] for k in keys
    )


def everything(case: dict) -> str:
    knows = case["knows"]
    brand = f" The brand is {knows['brand']}." if knows["brand"] else ""
    return (
        f"{case['first_message']}. It's {knows['what']}, {knows['colour']}.{brand} "
        f"{knows['looks']}. {knows['detail']}."
    )


def lost_on(case: dict) -> date:
    return datetime.now(IST).date() - timedelta(days=case["lost_days_ago"])


async def file_text(
    session: AsyncSession, staff: StaffAccount, operator_id: uuid.UUID, case: dict, text: str
) -> LostReport:
    # a staff-filed report has no limit per account
    return await reports.file_walk_in_report(
        session,
        staff,
        transit_operator_id=operator_id,
        text=text,
        lost_on=lost_on(case),
        lost_location=case["place"],
    )


async def chat(
    session: AsyncSession,
    sessions: async_sessionmaker[AsyncSession],
    operator_id: uuid.UUID,
    case: dict,
    item: FoundItem,
) -> tuple[LostReport, dict]:
    """Lets the assistant question the passenger, then sends its draft unchanged, as the review
    page does. Also returns what the chat itself was like."""
    operator = await session.get_one(TransitOperator, operator_id)
    facts = {
        **{k: v for k, v in case["knows"].items() if v},
        "network": operator.name,
        "place": case["place"],
        "day": f"On {lost_on(case):%-d %B}",
    }
    for attempt in range(1, MAX_ATTEMPTS + 1):
        graph, chat_id = assistant.build_assistant(InMemorySaver()), uuid.uuid4()
        said = [case["first_message"]]
        shown, questions = False, 0
        while True:
            events = [e async for e in assistant.reply(graph, chat_id, said[-1], sessions)]
            end = events.pop()
            reply = "".join(e.get("text", "") for e in events)
            cards = [i["reference_code"] for e in events for i in e.get("items", [])]
            shown = shown or item.reference_code in cards
            if end["finished"] or "?" not in reply:  # done, or the model failed
                break
            questions += 1
            said.append(answer(reply, facts))
        all_asked = questions >= get_settings().recovery_assistant_max_questions
        if reply and (all_asked or not end["finished"]):  # finished early means the model failed
            break
        print(f"  the chat's model call failed, starting it again in {60 * attempt}s")
        await asyncio.sleep(60 * attempt)
    else:
        raise RuntimeError("The model keeps failing. Try again later.")
    state = await graph.aget_state({"configurable": {"thread_id": str(chat_id)}})
    draft = assistant.ReportDraft(**end["draft"])
    account = PublicAccount(email=f"{chat_id}@example.com")  # a new one, so no report limit
    session.add(account)
    await session.flush()
    report = await reports.file_report(
        session,
        account,
        transit_operator_id=operator.id,
        text=draft.english_text or ". ".join(said),
        lost_on=lost_on(case),
        lost_location=case["place"],
        draft=draft,
    )
    calls = sum(isinstance(m, AIMessage) for m in state.values["messages"])
    return report, {"shown": shown, "questions": questions, "calls": calls}


async def score(
    session: AsyncSession, report: LostReport, case: dict, item: FoundItem, model: bool
) -> dict:
    """Reads and indexes the report the way the app does, then finds the right item's place."""
    if not model:  # straight to the app's last resort: open with the person's own words
        report.extraction_failed_attempts = MAX_ATTEMPTS - 1
    await session.commit()
    while True:
        try:
            await reports.extract_lost_report(session, report.id)
            break
        except TryAgainLater as e:
            print(f"  the model call failed, waiting {e.seconds}s")
            await asyncio.sleep(e.seconds)
    await indexing.index_lost_report(session, report.id)
    await session.commit()
    await session.refresh(report)
    ranked = list(await matching.likely_items(session, report))
    found = item.id in ranked
    wrong = next((i for i in ranked if i != item.id), None)
    return {
        "rank": ranked.index(item.id) + 1 if found else None,
        "filled": filled(report, case),
        "right_alert": model and found and await alerts(session, item, report),
        "wrong_alert": model
        and wrong is not None
        and await alerts(session, await session.get_one(FoundItem, wrong), report),
        "unread": model and report.extraction_failed_attempts >= MAX_ATTEMPTS,
    }


async def alerts(session: AsyncSession, item: FoundItem, report: LostReport) -> bool:
    """Whether the app would tell this person about the item, from the public fields."""
    await session.refresh(item)  # indexing leaves some of its fields unloaded
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            answer = await matching._ask_model(matching._Pair(item, report, 0))
            return answer.verdict == "same"
        except Exception as e:  # unusable answer, timeout, rate limit
            print(f"  match check failed ({e!r:.200}), waiting {60 * attempt}s")
            await asyncio.sleep(60 * attempt)
    raise RuntimeError("The model keeps failing. Try again later.")


def filled(report: LostReport, case: dict) -> tuple[int, int]:
    """How many of the things this person knows the report holds, out of how many."""
    knows = case["knows"]
    checks = [
        report.category_slug == case["category_slug"],
        bool(report.colour),
        bool(report.specific_details),
    ]
    if knows["brand"]:
        checks.append((report.brand or "").casefold() == knows["brand"].casefold())
    return sum(checks), len(checks)


def line(name: str, results: list[dict], model: bool) -> str:
    def share(hits: int, total: int = len(results)) -> str:
        return f"{hits}/{total} ({hits / total:.0%})"

    cells = [share(sum(1 for r in results if r["rank"] and r["rank"] <= k)) for k in (1, 5, 10)]
    if model:
        cells += [share(sum(r[k] for r in results)) for k in ("right_alert", "wrong_alert")]
        cells.append(share(*(sum(r["filled"][i] for r in results) for i in (0, 1))))
    else:
        cells += ["not measured"] * 3
    return f"| {' | '.join([name, *cells])} |"


async def main(model: bool) -> None:
    engine = create_async_engine(get_settings().database_url)
    lines = PROGRESS.read_text().splitlines() if model and PROGRESS.exists() else []
    done: dict[str, dict] = dict(json.loads(x) for x in lines)
    names = ("form", "assistant", "everything") if model else ("form", "everything")
    results: dict[str, list[dict]] = {name: [] for name in names}
    sessions = async_sessionmaker(engine, expire_on_commit=False)  # for the assistant's tools
    async with AsyncSession(engine, expire_on_commit=False) as session:
        await seed.seed(session)
        await session.commit()
        items = list(await session.scalars(select(FoundItem)))
        for item in items:
            await indexing.index_found_item(session, item.id)
        await session.commit()
        staff = (await session.scalars(select(StaffAccount))).one()  # the supervisor
        operators = {
            c.short_code: c.transit_operator_id
            for c in await session.scalars(select(ServiceCounter))
        }
        for number, case in enumerate(CASES, 1):
            row = INVENTORY[case["inventory_line"] - 1]
            [item] = [i for i in items if is_row(i, row)]
            for name in names:
                key = json.dumps([get_settings().chat_model, len(items), number, name])
                if key not in done:
                    about_chat: dict = {}
                    if name == "assistant":
                        report, about_chat = await chat(
                            session, sessions, operators[row["counter"]], case, item
                        )
                    else:
                        text = case["first_message"] if name == "form" else everything(case)
                        report = await file_text(
                            session, staff, operators[row["counter"]], case, text
                        )
                    done[key] = await score(session, report, case, item, model) | about_chat
                    if model:
                        with PROGRESS.open("a") as f:
                            f.write(json.dumps([key, done[key]]) + "\n")
                results[name].append(done[key])
            ranks = "  ".join(
                f"{name} {runs[-1]['rank'] or '-':>2}" for name, runs in results.items()
            )
            print(f"{number:>2}  {ranks}  {row['public_summary']}")
    await engine.dispose()

    table = [
        "| Report | Right item first | In the top 5 | In the top 10 | Alert for the right item "
        "| Alert for the best wrong one | Fields filled |",
        "|---|---|---|---|---|---|---|",
        *(line(LABELS[name], runs, model) for name, runs in results.items()),
    ]
    if model:
        chats = results["assistant"]
        questions, calls = (sum(c[k] for c in chats) / len(chats) for k in ("questions", "calls"))
        table.append(
            f"\nThe assistant asked {questions:.1f} questions and made {calls:.1f} model calls per "
            f"chat. It showed the right item in {sum(c['shown'] for c in chats)} of {len(chats)}."
        )
    print("\n" + "\n".join(table))
    unread = sum(r["unread"] for runs in results.values() for r in runs)
    if unread:
        print(f"\n{unread} reports were never read by the model. Run again before using this.")
    elif model:
        (HERE / "results.md").write_text(
            f"# Lost report results\n\n{datetime.now(IST):%d %B %Y}, "
            f"{get_settings().chat_model}, {len(CASES)} "
            f"synthetic cases among {len(items)} items.\n\n" + "\n".join(table) + "\n"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-model", action="store_true")
    parser.add_argument("--items", type=int, default=len(INVENTORY))
    parser.add_argument("--cases", type=int, default=len(CASES))
    args = parser.parse_args()
    CASES = CASES[: args.cases]
    if args.no_model:

        def no_model() -> None:
            raise RuntimeError("running without a model")

        reports.get_chat_model = no_model
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as rows:
        # The generator's first 300 rows are always the demo items, so the cases still fit.
        rows.writelines(json.dumps(row) + "\n" for row in inventory(args.items))
        rows.flush()
        seed.INVENTORY = Path(rows.name)
        use_throwaway_database()
        asyncio.run(main(model=not args.no_model))
