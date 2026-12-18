"""Does public search find the right item, and how fast? (CAPSTONE_ARCHITECTURE.md section 18)

    make searches                         300 demo items
    make searches args="--items 3000"     a busier network

Free: search uses a local embedding model and no chat model.

datasets/searches.jsonl has 150 queries written by hand the way people type them. 120 are for one
demo item each, in other words than its own, and 30 are for things nobody handed in. The right item
has to come back itself: an identical one at another counter doesn't count.

Quality compares keywords alone, meaning (vectors) alone, and both, which is what the app does,
then both again narrowed to the right item's network and its hand-in day as the day lost.
Speed starts the real API on the same data and times GET /search, with every query sent 5 times:
once with the words alone, and once with the right item's network and its hand-in day as the day
lost, as a passenger who fills in both would send them.

The data is synthetic. Uses its own throwaway database, `<name>_eval`, and Redis database 13.
"""

import argparse
import asyncio
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path

import generate  # evals/lostfound/generate.py
import httpx
from run import HERE, INVENTORY, is_row, use_throwaway_database
from sqlalchemy import ColumnElement, and_, cast, func, literal, make_url, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app import seed
from core.config import get_settings
from core.db.models import FoundItem, ServiceCounter, TransitOperator
from core.llm import get_embeddings
from core.lostfound import indexing
from core.lostfound.hours import IST
from core.lostfound.search import hybrid, narrowed, searchable

SEARCHES = [json.loads(x) for x in (HERE / "datasets/searches.jsonl").read_text().splitlines()]
PORT, REPEATS, VISITORS = 8013, 5, 20
WAYS = ("Keywords only", "Meaning only", "Both (the app)")
NARROWED = "Both, with network and day"
FILTERS: dict[str, dict[str, str]] = {}  # query -> its right item's network and day, from quality()


async def ranks(
    session: AsyncSession, query: str, item: FoundItem | None, narrow: list[ColumnElement[bool]]
) -> dict[str, int | None]:
    """The item's place in each way of searching, or for a query with no right item, 0 when
    nothing came back and None when something did."""
    settings = get_settings()
    vector = await asyncio.to_thread(get_embeddings().embed_query, query)
    words = func.websearch_to_tsquery("simple", query)
    floor = settings.recovery_search_min_similarity
    places = {}
    for way, (text, similarity) in zip(
        WAYS,
        ((words, 2.0), (cast(literal(""), TSQUERY), floor), (words, floor)),  # 2.0: no vector hits
        strict=True,
    ):
        settings.recovery_search_min_similarity = similarity
        found = list(await hybrid(session, FoundItem, searchable(), text, vector))[:10]
        if item is None:
            places[way] = None if found else 0
        else:
            places[way] = found.index(item.id) + 1 if item.id in found else None
    if item is not None:
        found = list(await hybrid(session, FoundItem, and_(searchable(), *narrow), words, vector))
        places[NARROWED] = found.index(item.id) + 1 if item.id in found[:10] else None
    return places


async def quality() -> list[str]:
    engine = create_async_engine(get_settings().database_url)
    results = []
    async with AsyncSession(engine, expire_on_commit=False) as session:
        await seed.seed(session)
        await session.commit()
        rows = list(await session.scalars(select(FoundItem)))
        for row in rows:
            await indexing.index_found_item(session, row.id)
        await session.commit()
        for search in SEARCHES:
            item, narrow = None, []
            if line := search["inventory_line"]:
                [item] = [i for i in rows if is_row(i, INVENTORY[line - 1])]
                counter = await session.get(ServiceCounter, item.current_service_counter_id)
                assert counter is not None  # every item sits at a counter
                lost_on = item.handed_in_at.astimezone(IST).date()
                FILTERS[search["query"]] = {
                    "operator_id": str(counter.transit_operator_id),
                    "lost_on": lost_on.isoformat(),
                }
                narrow = narrowed(TransitOperator.id == counter.transit_operator_id, lost_on)
            results.append((search, await ranks(session, search["query"], item, narrow)))
    await engine.dispose()

    wanted = [(s["query"], r) for s, r in results if s["inventory_line"]]
    nothing = [r for s, r in results if not s["inventory_line"]]
    table = [
        f"{len(rows)} items, {len(wanted)} queries with a right item and {len(nothing)} without.",
        "",
        "| Search | Right item first | In the top 5 | In the top 10 | MRR "
        "| Finds nothing when there is nothing |",
        "|---|---|---|---|---|---|",
    ]
    for way in (*WAYS, NARROWED):
        places = [r[way] for _, r in wanted]
        hits = [sum(1 for p in places if p and p <= k) for k in (1, 5, 10)]
        cells = [f"{h}/{len(places)} ({h / len(places):.0%})" for h in hits]
        mrr = sum(1 / p for p in places if p) / len(places)
        empty = f"{sum(r[way] == 0 for r in nothing)}/{len(nothing)}" if way in WAYS else "n/a"
        table.append(f"| {way} | {' | '.join(cells)} | {mrr:.2f} | {empty} |")
    missed = [q for q, r in wanted if not r[WAYS[2]] or r[WAYS[2]] > 5]
    print("Not in the top 5:\n" + "\n".join(f"  {q}" for q in missed))
    return table


async def timings(
    send: Callable[[str], Awaitable[float]], at_once: int, queries: list[str]
) -> list[float]:
    queue = queries * REPEATS
    seconds: list[float] = []

    async def visitor() -> None:
        while queue:
            seconds.append(await send(queue.pop()))

    await asyncio.gather(*(visitor() for _ in range(at_once)))
    return sorted(seconds)


def speed() -> list[str]:
    redis = make_url(get_settings().redis_url).set(database="13")
    limits = ("RECOVERY_SEARCH_PER_IP_MINUTE", "RECOVERY_SEARCH_PER_IP_HOUR")
    env = os.environ | dict.fromkeys(limits, "1000000")  # every query comes from one address
    env["REDIS_URL"] = redis.render_as_string(hide_password=False)
    command = [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT)]
    api = subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return asyncio.run(time_searches())
    finally:
        api.terminate()
        api.wait()


async def time_searches() -> list[str]:
    table = [
        "| Visitors at once | Network and day | Half are under | 95% are under | Slowest |",
        "|---|---|---|---|---|",
    ]
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{PORT}", timeout=60) as client:
        for _ in range(120):  # it loads the embedding model before it answers
            try:
                await client.get("/health")
                break
            except httpx.TransportError:
                await asyncio.sleep(0.5)

        for filtered in (False, True):

            async def send(query: str, filtered: bool = filtered) -> float:
                params = {"q": query} | (FILTERS[query] if filtered else {})
                start = time.perf_counter()
                (await client.get("/search", params=params)).raise_for_status()
                return time.perf_counter() - start

            queries = list(FILTERS) if filtered else [s["query"] for s in SEARCHES]
            for at_once in (1, VISITORS):
                took = await timings(send, at_once, queries)
                p50, p95 = (took[math.ceil(len(took) * p) - 1] for p in (0.5, 0.95))
                cells = " | ".join(f"{s * 1000:.0f} ms" for s in (p50, p95, took[-1]))
                table.append(f"| {at_once} | {'yes' if filtered else 'no'} | {cells} |")
    return table


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--items", type=int, default=len(INVENTORY))
    args = parser.parse_args()
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as rows:
        # The generator's first 300 rows are always the demo items, so the queries still fit.
        rows.writelines(json.dumps(row) + "\n" for row in generate.inventory(args.items))
        rows.flush()
        seed.INVENTORY = Path(rows.name)
        use_throwaway_database()
        lines = [*asyncio.run(quality()), "", *speed()]
    print("\n" + "\n".join(lines))
    if args.items == len(INVENTORY):
        (HERE / "searches_results.md").write_text(
            f"# Search results\n\n{datetime.now(IST):%d %B %Y}, synthetic data.\n\n"
            + "\n".join(lines)
            + "\n"
        )
