"""The report assistant (CAPSTONE_ARCHITECTURE.md section 9): a tool loop that turns a vague
message into a report draft, one question at a time.

    model -> tools -> model -> ... -> a reply to the passenger

The messages and the draft live in the LangGraph checkpointer, under the conversation's id. The
tools read public data only, and nothing here writes a report: the passenger sends it.
"""

import asyncio
import json
import logging
import operator
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Annotated, Any, cast

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import ToolException, tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode, ToolRuntime
from langgraph.runtime import Runtime
from langgraph.types import Command
from pydantic import Field, field_validator
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.db.models import (
    AssistantConversation,
    ServiceCounter,
    TransitOperator,
)
from core.llm import get_chat_model
from core.lostfound.categories import CATEGORIES, DETAIL_KINDS, CategorySlug
from core.lostfound.guards import id_last4
from core.lostfound.hours import IST, open_status
from core.lostfound.reports import ExtractedReport
from core.lostfound.search import narrowed, search_items
from core.prompts import load_prompt

log = logging.getLogger(__name__)

TOOLS_PER_TURN = 4  # then the model has to answer the passenger


class ReportDraft(ExtractedReport):
    """What the passenger has said so far. Every field can still be missing."""

    # A draft may have no text yet, unlike a finished report.
    english_text: str | None = Field(default=None, max_length=1000)  # pyright: ignore[reportIncompatibleVariableOverride]
    network: str | None = None  # a transit operator's name
    lost_on: date | None = None
    lost_location: str | None = Field(default=None, max_length=200)

    @field_validator("lost_on")
    @classmethod
    def _not_in_the_future(cls, day: date | None) -> date | None:
        if day and day > datetime.now(IST).date():
            raise ValueError("The date can't be in the future.")
        return day


class AssistantState(MessagesState):
    report_draft: dict[str, Any]  # ReportDraft as JSON, with only the fields that are known
    model_seconds: Annotated[float, operator.add]
    finished: bool  # no more messages: the last reply was given, or the model failed


type Sessions = Callable[[], AbstractAsyncContextManager[AsyncSession]]


@dataclass
class Context:
    sessions: Sessions  # a tool opens its own, so no connection is held while the model thinks
    networks: list[str]


def _use_a_lookup(runtime: ToolRuntime[Context, AssistantState]) -> None:
    used = sum(
        isinstance(m, ToolMessage) and m.name != "update_report_draft"
        for m in runtime.state["messages"]
    )
    if used >= get_settings().recovery_assistant_max_tool_calls:
        raise ToolException("No lookups left in this chat. Finish the report without them.")


@tool
async def search_found_items(
    query: Annotated[str, "What the item looks like, in a few words: 'navy blue backpack'"],
    runtime: ToolRuntime[Context, AssistantState],
) -> str:
    """Items handed in at the counters. Keeps to the network and day already in the draft."""
    _use_a_lookup(runtime)
    draft = ReportDraft(**runtime.state.get("report_draft", {}))
    network = TransitOperator.name == draft.network if draft.network else None
    where = narrowed(network, draft.lost_on)
    async with runtime.context.sessions() as session:
        items = await search_items(session, query[:200], datetime.now(UTC), 5, *where)
    if items:
        runtime.stream_writer({"items": items})
    return json.dumps(items, default=str) if items else "Nothing like that has been handed in."


@tool
async def get_service_counter(
    name: Annotated[str, "A station or counter name, or part of one"],
    runtime: ToolRuntime[Context, AssistantState],
) -> str:
    """Where a lost and found counter is and when it's open."""
    _use_a_lookup(runtime)
    columns = (ServiceCounter.station_name, ServiceCounter.display_name, ServiceCounter.short_code)
    async with runtime.context.sessions() as session:
        rows = await session.execute(
            select(ServiceCounter, TransitOperator.name)
            .join(TransitOperator)
            .where(or_(*(c.icontains(name.strip(), autoescape=True) for c in columns)))
            .order_by(ServiceCounter.display_name)
            .limit(5)
        )
        now = datetime.now(UTC)
        found = [
            {
                "counter": counter.display_name,
                "station": counter.station_name,
                "network": network,
                "where": counter.location_note,
                "open": open_status(counter.opening_hours, now),
            }
            for counter, network in rows
        ]
    return json.dumps(found) if found else "No counter with that name."


@tool
async def update_report_draft(
    runtime: ToolRuntime[Context, AssistantState],
    english_text: Annotated[str | None, "The whole description so far, in plain English"] = None,
    network: str | None = None,
    category_slug: CategorySlug | None = None,
    colour: str | None = None,
    brand: str | None = None,
    specific_details: Annotated[dict[str, str] | None, "Detail kind to what was said"] = None,
    lost_on: Annotated[str | None, "YYYY-MM-DD, the earliest likely day"] = None,
    lost_location: Annotated[str | None, "Station, line, train or platform"] = None,
) -> Command:
    """Saves what the passenger said. Fields you leave out keep their value."""
    if network:
        same = [n for n in runtime.context.networks if n.casefold() == network.strip().casefold()]
        if not same:
            raise ToolException(f"network must be one of: {', '.join(runtime.context.networks)}")
        network = same[0]
    draft = dict(runtime.state.get("report_draft", {}))
    details = {**draft.get("specific_details", {}), **(specific_details or {})}
    if number := details.get("id_number_last4"):
        details["id_number_last4"] = id_last4(number)
    given = {
        "english_text": english_text,
        "network": network,
        "category_slug": category_slug,
        "colour": colour,
        "brand": brand,
        "lost_on": lost_on,
        "lost_location": lost_location,
    }
    draft |= {k: v for k, v in given.items() if v} | {"specific_details": details}
    saved = ReportDraft(**draft).model_dump(mode="json", exclude_none=True)
    reply = ToolMessage(
        json.dumps(saved), name="update_report_draft", tool_call_id=runtime.tool_call_id or ""
    )
    return Command(update={"report_draft": saved, "messages": [reply]})


TOOLS = [search_found_items, get_service_counter, update_report_draft]


def _tool_error(e: Exception) -> str:
    """Tells the model what to correct. A failure that isn't about its input says nothing."""
    if isinstance(e, ToolException | ValueError):
        return str(e)
    log.warning("assistant tool failed: %s", type(e).__name__)  # no content
    return "That didn't work. Carry on without it."


async def _ask_model(state: AssistantState, runtime: Runtime[Context]) -> dict[str, Any]:
    settings = get_settings()
    messages = state["messages"]
    replies = sum(isinstance(m, AIMessage) and not m.tool_calls for m in messages)
    last_reply = replies >= settings.recovery_assistant_max_questions
    turn = len(messages) - max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    can_use_tools = turn <= 2 * TOOLS_PER_TURN  # each use adds a call and its result
    prompt = (
        load_prompt("report_assistant")
        .replace("{today}", f"{datetime.now(IST):%A %d %B %Y}")
        .replace("{networks}", ", ".join(runtime.context.networks))
        .replace("{categories}", ", ".join(CATEGORIES))
        .replace("{detail_kinds}", ", ".join(DETAIL_KINDS))
    )
    if last_reply:
        prompt += "\n\nThis is your last reply. Don't ask anything. Do step 5."
    model = get_chat_model().bind_tools(TOOLS, tool_choice="auto" if can_use_tools else "none")
    start = time.perf_counter()
    try:
        left = settings.recovery_assistant_timeout_s - state.get("model_seconds", 0)
        async with asyncio.timeout(left):
            answer = await model.ainvoke([SystemMessage(prompt), *_complete(messages)])
        # One tool at a time, so each one sees the draft and the count the last one left.
        calls = answer.tool_calls[:1] if can_use_tools else []
        if not calls and not answer.text.strip():
            raise ValueError("empty answer")
    except Exception as e:  # out of time, rate limit, unusable answer: the draft stands
        log.warning("assistant model call failed: %s", type(e).__name__)  # no content
        return {"finished": True, "model_seconds": time.perf_counter() - start}
    return {
        "messages": [AIMessage(answer.text, tool_calls=calls, id=answer.id)],
        "model_seconds": time.perf_counter() - start,
        "finished": last_reply and not calls,
    }


def _complete(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Leaves out a tool call that never got its result, because the passenger closed the page in
    the middle. Model providers refuse a conversation that has one."""
    done = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    return [
        m
        for m in messages
        if not (isinstance(m, AIMessage) and any(c["id"] not in done for c in m.tool_calls))
    ]


def _next(state: AssistantState) -> str:
    last = state["messages"][-1]
    return "tools" if isinstance(last, AIMessage) and last.tool_calls else END


AssistantGraph = CompiledStateGraph[AssistantState, Context, AssistantState, AssistantState]


def build_assistant(checkpointer: BaseCheckpointSaver) -> AssistantGraph:
    graph = StateGraph(AssistantState, context_schema=Context)
    graph.add_node("model", _ask_model)
    graph.add_node("tools", ToolNode(TOOLS, handle_tool_errors=_tool_error))
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", _next, ["tools", END])
    graph.add_edge("tools", "model")
    return graph.compile(checkpointer=checkpointer)


async def reply(
    graph: AssistantGraph, conversation_id: uuid.UUID, text: str, sessions: Sessions
) -> AsyncIterator[dict[str, Any]]:
    """Answers one passenger message. Yields {"text"} pieces as they're written, {"items"} when a
    search finds some, and last {"draft", "finished"}. Once finished, a chat takes no more
    messages. The caller checks whose conversation it is."""
    config: RunnableConfig = {"configurable": {"thread_id": str(conversation_id)}}
    if not (await graph.aget_state(config)).values.get("finished"):
        async with sessions() as session:
            names = await session.scalars(select(TransitOperator.name).order_by("name"))
            context = Context(sessions, list(names))
            await session.execute(
                update(AssistantConversation)
                .where(AssistantConversation.id == conversation_id)
                .values(last_message_at=func.now())
            )
        said_in = None
        async for mode, data in graph.astream(
            cast(AssistantState, {"messages": [HumanMessage(text)]}),
            config,
            context=context,
            stream_mode=["messages", "custom"],
        ):
            if mode == "custom":
                yield cast(dict[str, Any], data)  # what our tools write
                continue
            message, metadata = cast(tuple[AIMessageChunk, dict[str, Any]], data)
            if metadata["langgraph_node"] == "model" and message.text:
                # What it says before and after using a tool are separate messages.
                gap = "\n\n" if said_in not in (None, message.id) else ""
                said_in = message.id
                yield {"text": gap + message.text}
    state = (await graph.aget_state(config)).values
    yield {"draft": state.get("report_draft", {}), "finished": state.get("finished", False)}


async def read_chat(graph: AssistantGraph, conversation_id: uuid.UUID) -> dict[str, Any]:
    """The whole chat as the passenger saw it, with the cards under the reply they came with."""
    state = (await graph.aget_state({"configurable": {"thread_id": str(conversation_id)}})).values
    messages: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    for m in state.get("messages", []):
        if isinstance(m, HumanMessage):
            messages.append({"role": "passenger", "text": m.text})
            items = []
        elif isinstance(m, ToolMessage) and m.name == search_found_items.name:
            if m.text.startswith("["):  # not "nothing like that" or an error
                items = json.loads(m.text)
        elif isinstance(m, AIMessage) and m.text:
            messages.append({"role": "assistant", "text": m.text, "items": items})
            items = []
    return {
        "messages": messages,
        "draft": state.get("report_draft", {}),
        "finished": state.get("finished", False),
    }
