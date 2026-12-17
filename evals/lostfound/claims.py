"""Do claim answers tell owners from strangers? (CAPSTONE_ARCHITECTURE.md section 18)

    make claims                        real model
    make claims args="--no-model"      free: a stand-in that judges exactly as labelled

datasets/claims.jsonl has 100 owners and 100 impostors. The owners answer in their own words, and
some forget or misremember. The impostors were written from the public summary and the questions.
Each claim goes through the app's own code: start the claim, send the answers, judge them.

- false accept: an impostor gets likely_owner. The target is 5% or lower
- false reject: an owner gets unlikely_owner. The target is 10% or lower

Every answer has a label, what a fair judge would say. The stand-in repeats the labels, so its
rates are what the scoring rules alone give. The real run also counts how often the model agrees.

The questions are the category templates. Claims are judged one by one and undone, so the limits on
accounts and items never step in: "several accounts" counts every guess.

A real run saves each result in claims_progress.jsonl, so after a rate limit the same command
carries on from there. Delete that file after changing a prompt. The data is synthetic.
"""

import argparse
import asyncio
import json
import uuid
from collections import Counter
from datetime import datetime
from typing import Any

from langchain_core.messages import AIMessage
from run import HERE, INVENTORY, is_row, use_throwaway_database
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app import seed
from core.config import get_settings
from core.db.models import (
    ClaimAnswer,
    FoundItem,
    FoundItemHiddenDetail,
    FoundItemVerificationQuestion,
    PublicAccount,
)
from core.lostfound import claims, judging
from core.lostfound.hours import IST
from core.lostfound.intake import TryAgainLater
from core.lostfound.questions import SPECIFICITY

CASES = [json.loads(x) for x in (HERE / "datasets/claims.jsonl").read_text().splitlines()]
PROGRESS = HERE / "claims_progress.jsonl"
RECOMMENDATIONS = ("likely_owner", "needs_more_proof", "unlikely_owner", "manual_check")


class Fair:
    """Stands in for the model and gives every answer its label."""

    case: dict = {}

    def bind(self, **_: Any) -> "Fair":
        return self

    async def ainvoke(self, _: Any) -> AIMessage:
        asked = [
            {"reason": "As labelled.", "verdict": self.case["answers"][kind][1]}
            for kind in SPECIFICITY
            if by_model(kind, self.case["answers"].get(kind, [None])[0])
        ]
        return AIMessage(json.dumps({"verdicts": asked}))


def by_model(kind: str, answer: str | None) -> bool:
    return answer is not None and kind not in judging.EXACT_KINDS


async def judge(session: AsyncSession, case: dict, item_id: uuid.UUID, code: str) -> dict:
    """The app's recommendation, and its verdict on each kind of detail."""
    claimant = PublicAccount(email=f"{uuid.uuid4()}@example.com")
    session.add(claimant)
    await session.flush()
    claim = await claims.start_claim(session, code, claimant)
    asked = (
        select(FoundItemHiddenDetail.detail_kind, FoundItemVerificationQuestion.id)
        .select_from(FoundItemVerificationQuestion)
        .join(
            FoundItemHiddenDetail,
            FoundItemHiddenDetail.id == FoundItemVerificationQuestion.hidden_detail_id,
        )
        .where(FoundItemVerificationQuestion.found_item_id == item_id)
    )
    answers = {
        question: case["answers"][kind][0] for kind, question in await session.execute(asked)
    }
    await claims.submit_answers(session, claim.id, claimant, answers)
    while claim.status == "judging_answers":
        try:
            await judging.judge_claim_answers(session, claim.id)
        except TryAgainLater as e:
            # An unusable answer is tried again, as in the app. A rate limit ends the run.
            if not isinstance(e.__cause__, ValueError) and (
                getattr(e.__cause__, "status_code", 0) != 400
            ):
                raise
    verdicts = await session.execute(
        asked.add_columns(ClaimAnswer.answer_verdict)
        .join(ClaimAnswer, ClaimAnswer.verification_question_id == FoundItemVerificationQuestion.id)
        .where(ClaimAnswer.claim_id == claim.id)
    )
    return {
        "recommendation": claim.system_recommendation,
        "verdicts": {kind: verdict for kind, _, verdict in verdicts},
    }


def tables(results: list[tuple[dict, dict]]) -> list[str]:
    def rate(who: str, recommendation: str) -> str:
        got = [r["recommendation"] for c, r in results if c["who"] == who]
        return (
            f"{got.count(recommendation)}/{len(got)} ({got.count(recommendation) / len(got):.0%})"
        )

    lines = [
        f"- False accepts (impostor gets `likely_owner`): {rate('impostor', 'likely_owner')}, "
        "target 5% or lower",
        f"- False rejects (owner gets `unlikely_owner`): {rate('owner', 'unlikely_owner')}, "
        "target 10% or lower",
        "",
        f"| Who | How they answer | Claims | {' | '.join(f'`{r}`' for r in RECOMMENDATIONS)} |",
        "|---|---|---|---|---|---|---|",
    ]
    counts = Counter((c["who"], c["how"], r["recommendation"]) for c, r in results)
    for who, how in dict.fromkeys(
        (w, h) for w in ("owner", "impostor") for w2, h, _ in counts if w == w2
    ):
        got = [counts[who, how, r] for r in RECOMMENDATIONS]
        lines.append(f"| {who} | {how} | {sum(got)} | {' | '.join(map(str, got))} |")
    return lines


async def main(model: bool) -> None:
    engine = create_async_engine(get_settings().database_url)
    lines = PROGRESS.read_text().splitlines() if model and PROGRESS.exists() else []
    done: dict[str, dict] = dict(json.loads(x) for x in lines)
    results = []
    async with AsyncSession(engine, expire_on_commit=False) as session:
        await seed.seed(session)
        await session.commit()
        rows = list(await session.scalars(select(FoundItem)))
        # Plain values: undoing a claim empties the loaded rows.
        items = {
            line: next((i.id, i.reference_code) for i in rows if is_row(i, INVENTORY[line - 1]))
            for line in {case["inventory_line"] for case in CASES}
        }
        for case in CASES:
            key = json.dumps([get_settings().chat_model, case])
            if key not in done:
                Fair.case = case
                try:
                    done[key] = await judge(session, case, *items[case["inventory_line"]])
                except TryAgainLater as e:
                    print(f"\nStopped after {len(results)} cases: {e.__cause__!r:.300}")
                    print("Results so far are saved. The same command carries on from here.")
                    break
                finally:
                    await session.rollback()
                if model:
                    with PROGRESS.open("a") as f:
                        f.write(json.dumps([key, done[key]]) + "\n")
            results.append((case, done[key]))
    await engine.dispose()

    agreed = judged = 0
    for case, result in results:
        worst = {"owner": "unlikely_owner", "impostor": "likely_owner"}[case["who"]]
        if result["recommendation"] == worst:
            print(f"WRONG  {case['who']}, {case['how']}, line {case['inventory_line']}")
        for kind, (answer, label) in case["answers"].items():
            if by_model(kind, answer) and (verdict := result["verdicts"][kind]):
                judged, agreed = judged + 1, agreed + (verdict == label)
                if verdict != label:
                    print(f"  {label} was judged {verdict}: {answer}")
    if len(results) < len(CASES):
        return
    table = tables(results)
    if model:
        table += ["", f"The model agreed with the label on {agreed} of {judged} answers."]
        (HERE / "claims_results.md").write_text(
            f"# Claim results\n\n{datetime.now(IST):%d %B %Y}, {get_settings().chat_model}, "
            f"{len(CASES)} synthetic claims.\n\n" + "\n".join(table) + "\n"
        )
    print("\n" + "\n".join(table))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-model", action="store_true")
    args = parser.parse_args()
    if args.no_model:
        judging.get_chat_model = Fair
    use_throwaway_database()
    asyncio.run(main(model=not args.no_model))
