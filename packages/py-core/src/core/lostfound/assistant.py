"""The report assistant (CAPSTONE_ARCHITECTURE.md section 9): a tool loop that turns a vague
message into a report draft, one question at a time.

    model -> tools -> model -> ... -> a reply to the passenger

The messages and the draft live in the LangGraph checkpointer, under the conversation's id. The
tools read public data only, and nothing here writes a report: the passenger sends it.
"""

import asyncio
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Annotated, Any, cast

from langchain_core.messages import (
    AIMessage,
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
from core.tracing import chat_turn, trace_metadata

log = logging.getLogger(__name__)

TOOLS_PER_TURN = 4  # then the model has to answer the passenger
SHOWN = "Here's your report."  # the card says the rest, and this stays true once it's sent
NOTHING_LIKE_IT = "Nothing like it has been handed in yet."
NOT_FOUND = "We couldn't find a matching item. Would you like to report yours as missing?"
NO_CLEAR_MATCH = (
    "These are the closest items handed in, but none is a clear match. "
    "Would you like to report yours as missing?"
)
# "(Waiting for your reply...)": the model narrating itself.
_WAITING = re.compile(
    r"\(?[^.?!()\n]*\bwait(?:ing)? for your (?:answer|reply|response)\b[^.?!()\n]*[.?!]*\)?", re.I
)
# 10+ digits (spaces, dashes or parentheses allowed): card, Aadhaar or phone numbers.
_LONG_NUMBER = re.compile(r"(?<!\d)(?<!\d\.)(?!\d{4}-\d\d-\d\d)\d(?:[ ()-]{0,2}\d){9,}")


def _redact_long_numbers(text: str) -> str:
    return _LONG_NUMBER.sub(lambda m: id_last4(m.group(0)), text)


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


def _next_question(draft: ReportDraft) -> str | None:
    """Asks for the first thing a report can't be sent without, or None if it has them all."""
    if len((draft.english_text or "").strip()) < 10:
        return "What did you lose, and what does it look like?"
    if not draft.network:
        return "Which network did you lose it on?"
    if not draft.lost_on:
        return "Which day did you lose it?"
    return None


class AssistantState(MessagesState):
    report_draft: dict[str, Any]  # ReportDraft as JSON, with only the fields that are known
    ready: bool  # the passenger sees the report, with a button to send it


type Sessions = Callable[[], AbstractAsyncContextManager[AsyncSession]]


@dataclass
class Context:
    sessions: Sessions  # a tool opens its own, so no connection is held while the model thinks
    networks: list[str]


@tool
async def search_found_items(
    query: Annotated[str, "What the item looks like, in a few words: 'navy blue backpack'"],
    runtime: ToolRuntime[Context, AssistantState],
) -> str:
    """Items handed in at the counters. Keeps to the network and day already in the draft."""
    draft = ReportDraft(**runtime.state.get("report_draft", {}))
    network = TransitOperator.name == draft.network if draft.network else None
    where = narrowed(network, draft.lost_on)
    async with runtime.context.sessions() as session:
        items = await search_items(session, query[:200], datetime.now(UTC), 5, *where)
    if items:
        runtime.stream_writer({"items": items})
    return json.dumps(items, default=str) if items else NOTHING_LIKE_IT


@tool
async def get_service_counter(
    name: Annotated[str, "A station or counter name, or part of one"],
    runtime: ToolRuntime[Context, AssistantState],
) -> str:
    """Where a lost and found counter is and when it's open."""
    term = name.strip()
    if not term:
        return "No counter with that name."
    columns = (ServiceCounter.station_name, ServiceCounter.display_name, ServiceCounter.short_code)
    async with runtime.context.sessions() as session:
        rows = await session.execute(
            select(ServiceCounter, TransitOperator.name)
            .join(TransitOperator)
            .where(or_(*(c.icontains(term, autoescape=True) for c in columns)))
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
    english_text: Annotated[
        str | None, "The item so far, in plain English, without the network, day or place"
    ] = None,
    network: str | None = None,
    category_slug: CategorySlug | None = None,
    colour: str | None = None,
    brand: str | None = None,
    specific_details: Annotated[dict[str, str] | None, "Detail kind to what was said"] = None,
    lost_on: Annotated[str | None, "The earliest likely day, only as YYYY-MM-DD"] = None,
    lost_location: Annotated[str | None, "Station, line, train or platform"] = None,
    next_question: Annotated[
        str | None,
        "The one short question to ask the passenger now. Leave it out if you'll search or show "
        "the report next",
    ] = None,
) -> Command:
    """Saves what the passenger said, and asks next_question. Fields you leave out keep their
    value. Pass an empty string to clear a field."""
    if network:
        same = [n for n in runtime.context.networks if n.casefold() == network.strip().casefold()]
        if not same:
            raise ToolException(f"network must be one of: {'; '.join(runtime.context.networks)}")
        network = same[0]
    draft = dict(runtime.state.get("report_draft", {}))
    details = {**draft.get("specific_details", {}), **(specific_details or {})}
    for kind, value in list(details.items()):
        if not isinstance(value, str):
            continue
        if kind == "id_number_last4":
            details[kind] = id_last4(value)
        elif kind != "serial_number":
            details[kind] = _redact_long_numbers(value)
    given: dict[str, Any] = {
        "english_text": _redact_long_numbers(english_text) if english_text else english_text,
        "network": network,
        "category_slug": category_slug,
        "colour": _redact_long_numbers(colour) if colour else colour,
        "brand": _redact_long_numbers(brand) if brand else brand,
        "lost_on": lost_on,
        "lost_location": _redact_long_numbers(lost_location) if lost_location else lost_location,
    }
    for key, value in given.items():
        if value == "":
            draft.pop(key, None)
        elif value is not None:
            draft[key] = value
    draft["specific_details"] = details
    saved = ReportDraft(**draft).model_dump(mode="json", exclude_none=True)
    reply = ToolMessage(
        json.dumps(saved), name="update_report_draft", tool_call_id=runtime.tool_call_id or ""
    )
    messages: list[AnyMessage] = [reply]
    question, mark, _ = _plain(next_question or "").partition("?")  # only the first one
    if mark and _offer(runtime.state["messages"], runtime.state.get("ready", False)) == NOT_FOUND:
        question = NOT_FOUND.removesuffix("?")
    if mark and not _presents_report(question + mark):
        runtime.stream_writer({"text": question + mark})
        messages.append(AIMessage(question + mark))  # ends the turn without another model call
    return Command(update={"report_draft": saved, "messages": messages})


@tool
async def show_report(runtime: ToolRuntime[Context, AssistantState]) -> Command:
    """Shows the passenger the finished report, with a button to send it."""
    messages, call_id = runtime.state["messages"], runtime.tool_call_id or ""
    if offer := _offer(messages, runtime.state.get("ready", False)):
        runtime.stream_writer({"text": offer})
        asked = ToolMessage("Not shown yet. Asked first.", name="show_report", tool_call_id=call_id)
        return Command(update={"messages": [asked, AIMessage(offer)]})
    if question := _next_question(ReportDraft(**runtime.state.get("report_draft", {}))):
        raise ToolException(f"Not shown, something is missing. Ask: {question}")
    runtime.stream_writer({"text": SHOWN})
    done = ToolMessage("Shown.", name="show_report", tool_call_id=call_id)
    return Command(update={"ready": True, "messages": [done, AIMessage(SHOWN)]})


TOOLS = [search_found_items, get_service_counter, update_report_draft, show_report]


def _tool_error(e: Exception) -> str:
    """Tells the model what to correct. A failure that isn't about its input says nothing."""
    if isinstance(e, ToolException | ValueError):
        return str(e)
    log.warning("assistant tool failed: %s", type(e).__name__)  # no content
    return "That didn't work. Carry on without it."


async def _ask_model(state: AssistantState, runtime: Runtime[Context]) -> dict[str, Any]:
    messages = state["messages"]
    turn = len(messages) - max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    can_use_tools = turn <= 2 * TOOLS_PER_TURN  # each use adds a call and its result
    prompt = (
        load_prompt("report_assistant")
        .replace("{today}", f"{datetime.now(IST):%A %d %B %Y (%Y-%m-%d)}")
        .replace("{networks}", "; ".join(runtime.context.networks))  # a name can have a comma
        .replace("{categories}", ", ".join(CATEGORIES))
        .replace("{detail_kinds}", ", ".join(DETAIL_KINDS))
    )
    model = get_chat_model().bind_tools(TOOLS, tool_choice="auto" if can_use_tools else "none")
    try:
        # The provider's own timeout is per try, and its client can try several times.
        async with asyncio.timeout(get_settings().chat_timeout_s):
            answer = await model.ainvoke(
                [SystemMessage(prompt), *_complete(messages)], {"run_name": "write-reply"}
            )
        # One tool at a time, so each one sees the draft and the count the last one left.
        calls = answer.tool_calls[:1] if can_use_tools else []
        text = _plain(answer.text)
        if not calls and not text:
            raise ValueError("empty answer")
    except Exception as e:  # out of time, over the provider's quota, unusable answer
        log.warning("assistant model call failed: %s", type(e).__name__)  # no content
        runtime.stream_writer({"error": type(e).__name__})
        return {}  # the message stays unanswered, so it can be tried again
    ready = state.get("ready", False)
    offer = None if calls else _offer(messages, ready)
    if calls and calls[0]["name"] == show_report.name:
        text = ""  # the tool says it
    elif calls and calls[0]["name"] == update_report_draft.name:
        if "?" in text:  # it asked beside the call, so the tool asks it once the save worked
            calls[0]["args"].setdefault("next_question", text)
        text = ""
    elif offer == NOT_FOUND:
        text = offer  # in the same words every time
    elif not calls and _presents_report(text):
        # It wrote the report out, or named the button, without show_report. The passenger gets
        # the report itself or, if it can't be sent yet, the question that's still open.
        question = offer or _next_question(ReportDraft(**state.get("report_draft", {})))
        text, ready = question or SHOWN, not question
    if text:
        runtime.stream_writer({"text": text})
    return {"messages": [AIMessage(text, tool_calls=calls, id=answer.id)], "ready": ready}


def _plain(text: str) -> str:
    """The chat shows plain text."""
    return _WAITING.sub("", text.replace("**", "")).strip()


def _offer(messages: list[AnyMessage], ready: bool) -> str | None:
    """Asks whether to report the item, if this turn's search found nothing close. Once a chat."""
    offers = (NOT_FOUND, NO_CLEAR_MATCH)
    if ready or any(isinstance(m, AIMessage) and m.text in offers for m in messages):
        return None
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            return None
        if isinstance(m, ToolMessage) and m.name == search_found_items.name:
            if m.text == NOTHING_LIKE_IT:
                return NOT_FOUND
            return NO_CLEAR_MATCH if m.text.startswith("[") else None  # else an error
    return None


def _presents_report(text: str) -> bool:
    said = text.lower()
    if "come back" in said:  # they don't want to report it
        return False
    return "send my report" in said or ("report" in said and "?" not in said)


def _unanswered(messages: list[AnyMessage]) -> str | None:
    """The passenger's last message, if the model never replied to it."""
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            return m.text
        if isinstance(m, AIMessage) and not m.tool_calls:
            return None
    return None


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


def _after_tools(state: AssistantState) -> str:
    """A tool that already answered the passenger ends the turn. Other results go to the model."""
    return END if isinstance(state["messages"][-1], AIMessage) else "model"


AssistantGraph = CompiledStateGraph[AssistantState, Context, AssistantState, AssistantState]


def build_assistant(checkpointer: BaseCheckpointSaver) -> AssistantGraph:
    graph = StateGraph(AssistantState, context_schema=Context)
    graph.add_node("model", _ask_model)
    graph.add_node("tools", ToolNode(TOOLS, handle_tool_errors=_tool_error))
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", _next, ["tools", END])
    graph.add_conditional_edges("tools", _after_tools, ["model", END])
    return graph.compile(checkpointer=checkpointer)


async def reply(
    graph: AssistantGraph, conversation_id: uuid.UUID, text: str, sessions: Sessions
) -> AsyncIterator[dict[str, Any]]:
    """Answers one passenger message. Yields each {"text"} once it's been checked, {"items"} when a
    search finds some, and last {"draft", "ready", "failed"}. After a failure, the same text
    again picks up where the model stopped. The caller checks whose conversation it is."""
    chat_id = str(conversation_id)
    config: RunnableConfig = {"configurable": {"thread_id": chat_id}}
    before = (await graph.aget_state(config)).values.get("messages", [])
    said_now = [] if _unanswered(before) == text else [HumanMessage(text)]
    async with sessions() as session:
        names = await session.scalars(select(TransitOperator.name).order_by("name"))
        context = Context(sessions, list(names))
        await session.execute(
            update(AssistantConversation)
            .where(AssistantConversation.id == conversation_id)
            .values(last_message_at=func.now())
        )
    with chat_turn("answer-passenger", chat_id, text) as (callbacks, said, errors):
        async for data in graph.astream(
            cast(AssistantState, {"messages": said_now}),
            {
                **config,
                "callbacks": callbacks,
                "run_name": "run-assistant",
                "metadata": trace_metadata(chat_id),
            },
            context=context,
            stream_mode="custom",  # what our nodes and tools write
        ):
            event = cast(dict[str, Any], data)
            if "error" in event:
                errors.append(event["error"])  # for the trace. The last event says it failed
                continue
            if "text" in event:
                # What it says before and after using a tool are separate messages.
                said.append(("\n\n" if said else "") + event["text"])
                event = {"text": said[-1]}
            yield event
    state = (await graph.aget_state(config)).values
    failed = _unanswered(state["messages"]) is not None
    yield {
        "draft": state.get("report_draft", {}),
        "ready": state.get("ready", False),
        "failed": failed,
    }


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
        "ready": state.get("ready", False),
        "failed": _unanswered(state.get("messages", [])) is not None,
    }
