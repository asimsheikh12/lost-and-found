# The chat fixture hangs its parts on the send function: send.db, send.op and so on.
# pyright: reportFunctionMemberAccess=false
import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import func

from core.config import get_settings
from core.lostfound import assistant, search
from core.lostfound.hours import IST
from tests import factories
from tests.conftest import FAKE_EMBEDDINGS

DMRC = "Delhi Metro Rail Corporation"


class Script(BaseChatModel):
    """Gives the next scripted answer, and remembers what it was sent. An exception is raised, and
    a number is a wait in seconds."""

    answers: list = []
    sent: list = []
    choices: list = []

    @property
    def _llm_type(self) -> str:
        return "script"

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        self.choices.append(tool_choice)
        return self

    def _generate(self, *args, **kwargs):
        raise NotImplementedError

    async def _agenerate(self, messages, *args, **kwargs):
        self.sent.append(messages)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int | float):
            await asyncio.sleep(answer)
            answer = "too late"
        message = AIMessage(answer) if isinstance(answer, str) else answer
        return ChatResult(generations=[ChatGeneration(message=message)])


def use(tool, **args):
    call = {"name": tool, "args": args, "id": uuid.uuid4().hex, "type": "tool_call"}
    return AIMessage("", tool_calls=[call])


def save(**fields):
    return use("update_report_draft", **fields)


@pytest.fixture
async def chat(db_session, monkeypatch):
    """chat(text, *answers) sends one message and returns (text, items, draft, failed)."""
    op = await factories.add(db_session, factories.operator(DMRC))
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))

    @asynccontextmanager
    async def sessions():
        yield db_session

    monkeypatch.setattr(search, "get_embeddings", lambda: FAKE_EMBEDDINGS)
    model = Script(answers=[], sent=[], choices=[])
    monkeypatch.setattr(assistant, "get_chat_model", lambda: model)
    graph, chat_id = assistant.build_assistant(InMemorySaver()), uuid.uuid4()

    async def send(text, *answers):
        model.answers[:] = answers
        events = [e async for e in assistant.reply(graph, chat_id, text, sessions)]
        end = events.pop()
        said = "".join(e.get("text", "") for e in events)
        items = [i["reference_code"] for e in events for i in e.get("items", [])]
        return said, items, end["draft"], end["failed"]

    send.model, send.graph, send.id = model, graph, chat_id
    send.config = {"configurable": {"thread_id": str(chat_id)}}
    send.db, send.op, send.counter, send.staff = db_session, op, counter, staff
    return send


async def add_item(chat, counter=None, **fields):
    item = factories.held_item(
        counter or chat.counter,
        chat.staff,
        **{"public_summary": "Purple Zorbex umbrella", "category_slug": "umbrella"} | fields,
    )
    return (await factories.add(chat.db, item)).reference_code


def tool_results(chat):
    return [m.text for m in chat.model.sent[-1] if isinstance(m, ToolMessage)]


async def test_answers_build_up_one_draft(chat):
    said, _, draft, failed = await chat(
        "I lost my umbrella on the metro",
        save(english_text="An umbrella.", category_slug="umbrella", network=DMRC.lower()),
        "What colour is it?",
    )
    assert said == "What colour is it?" and not failed
    assert draft["network"] == DMRC  # spelled as ours, so the report can find its operator

    *_, draft, _ = await chat(
        "Purple, with a sticker. Card 4111 1111 1111 1234 was with it",
        save(
            colour="purple",
            specific_details={"marks": "a sticker", "id_number_last4": "4111 1111 1111 1234"},
        ),
        "Where did you lose it?",
    )
    assert draft == {
        "english_text": "An umbrella.",
        "category_slug": "umbrella",
        "network": DMRC,
        "colour": "purple",
        "specific_details": {"marks": "a sticker", "id_number_last4": "1234"},
    }


@pytest.mark.parametrize(
    "fields",
    [
        {"network": "Mumbai Metro"},
        {"category_slug": "spaceship"},
        {"lost_on": f"{datetime.now(IST).date() + timedelta(days=1)}"},
        {"lost_on": "yesterday"},
    ],
)
async def test_the_model_is_told_about_a_bad_value_and_the_draft_is_kept(chat, fields):
    said, _, draft, _ = await chat(
        "my red bag", save(colour="red"), save(**fields), "Which network was it?"
    )
    assert said == "Which network was it?" and draft["colour"] == "red"
    assert not set(fields) & set(draft)
    assert next(iter(fields)) in tool_results(chat)[-1]  # it names the field to correct


async def test_saving_and_asking_take_one_model_call(chat):
    asks = save(colour="red", next_question="Where was it? And **when**? (Waiting for your reply…)")
    said, _, draft, failed = await chat("my red bag", asks)
    assert (said, draft["colour"], failed) == ("Where was it?", "red", False)
    assert len(chat.model.sent) == 1

    beside = save(brand="Wildcraft")
    beside.content = "Which day did you lose it?"  # beside the call, not in it
    said, _, draft, _ = await chat("a Wildcraft one", beside)
    assert (said, draft["brand"]) == ("Which day did you lose it?", "Wildcraft")
    assert len(chat.model.sent) == 2
    kept = await assistant.read_chat(chat.graph, chat.id)
    assert [m["text"] for m in kept["messages"] if m["role"] == "assistant"] == [
        "Where was it?", "Which day did you lose it?",
    ]  # fmt: skip


async def test_nothing_is_asked_before_the_save_worked(chat):
    bad = save(network="Mumbai Metro", next_question="Which day?")
    said, *_ = await chat("a bag, Mumbai Metro", bad, "This service doesn't cover Mumbai Metro.")
    assert said == "This service doesn't cover Mumbai Metro."


@pytest.mark.parametrize("not_a_question", ["Got it.", "Shall I send my report?"])
async def test_a_save_without_a_real_question_goes_back_to_the_model(chat, not_a_question):
    said, *_ = await chat("red", save(colour="red", next_question=not_a_question), "Which day?")
    assert said == "Which day?"


async def test_the_model_waiting_out_loud_is_left_out(chat):
    # Word for word from a real chat.
    said, *_ = await chat(
        "a bag",
        "Which day did you lose the bag?We’ll wait for your answer.(Waiting for your reply…)",
    )
    assert said == "Which day did you lose the bag?"


async def test_a_search_shows_cards_from_the_drafts_network_and_days(chat):
    here = await add_item(chat)
    before = func.now() - timedelta(days=9)  # before the loss
    await add_item(chat, handed_in_at=before, created_at=before)
    other = await factories.add(chat.db, factories.operator("Indian Railways"))
    station = await factories.add(chat.db, factories.counter(other, "NDLS-1"))
    await add_item(chat, station)

    today = f"{datetime.now(IST).date()}"
    said, items, *_ = await chat(
        "umbrella",
        save(network=DMRC, lost_on=today),
        use("search_found_items", query="purple zorbex"),
        "Is one of these yours?",
    )
    assert items == [here] and said == "Is one of these yours?"
    shown = json.loads(tool_results(chat)[-1])[0]
    assert set(shown) == {
        "reference_code", "summary", "category_slug", "handed_in_at", "counter_name",
        "in_transit", "open_status", "location_note", "map_url", "has_photo",
    }  # fmt: skip


async def test_counter_lookup_by_station(chat):
    await chat("where is it?", use("get_service_counter", name="rajiv"), "At gate 4.")
    [found] = json.loads(tool_results(chat)[-1])
    assert (found["counter"], found["network"]) == ("RCK-1 counter", DMRC)
    await chat("and here?", use("get_service_counter", name="%"), "I don't know that one.")
    assert tool_results(chat)[-1] == "No counter with that name."
    await chat("where?", use("get_service_counter", name="   "), "Which station?")
    assert tool_results(chat)[-1] == "No counter with that name."


async def test_long_numbers_are_shortened_and_fields_can_be_cleared(chat):
    *_, draft, _ = await chat(
        "My SBI card 4111 1111 1111 1234, serial 123456789012",
        save(
            english_text="SBI debit card 4111 1111 1111 1234",
            brand="Nike",
            specific_details={"contents": "phone 98765 43210", "serial_number": "123456789012"},
        ),
        "Which network?",
    )
    assert draft["english_text"] == "SBI debit card 1234"
    assert draft["specific_details"] == {"contents": "phone 3210", "serial_number": "123456789012"}
    assert draft["brand"] == "Nike"

    *_, draft, _ = await chat("Actually no brand", save(brand=""), "Which day?")
    assert "brand" not in draft


async def is_shown(chat):
    return (await assistant.read_chat(chat.graph, chat.id))["ready"]


async def test_the_report_is_shown_only_once_it_has_what_sending_needs(chat):
    saved = save(english_text="A red bag.", network=DMRC)
    await chat("red bag", saved, use("show_report"), "Which day?")
    assert "Which day" in tool_results(chat)[-1]
    assert not await is_shown(chat)

    show = use("show_report")
    show.content = "**Item:** a red bag"  # the report says it better
    calls = len(chat.model.sent)
    said, *_ = await chat("today", save(lost_on=f"{datetime.now(IST).date()}"), show)
    assert said == assistant.SHOWN and await is_shown(chat)
    assert len(chat.model.sent) == calls + 2  # no call just to say it's there

    said, _, draft, _ = await chat("it's blue", save(colour="blue"), use("show_report"))
    assert (said, draft["colour"]) == (assistant.SHOWN, "blue")


@pytest.fixture
def found(monkeypatch):
    """What the search finds."""
    items: list[dict] = []

    async def search(*args):
        return list(items)

    monkeypatch.setattr(assistant, "search_items", search)
    return items


@pytest.mark.parametrize(
    "after",
    [
        # From a real chat, which searched before it saved.
        [save(brand="Adidas"), "We couldn't find any. Would you like to see the draft report?"],
        [save(brand="Adidas", next_question="Which day did you lose it?")],
        [save(brand="Adidas"), use("show_report")],
    ],
)
async def test_after_finding_nothing_it_asks_whether_to_report_the_item(chat, found, after):
    await chat("my bag", save(english_text="A black bag.", network=DMRC), "What brand?")
    said, _, draft, _ = await chat("Adidas", use("search_found_items", query="black bag"), *after)
    assert said == assistant.NOT_FOUND and draft["brand"] == "Adidas" and not await is_shown(chat)

    said, *_ = await chat("yes", save(next_question="Which day did you lose it?"))
    assert said == "Which day did you lose it?"
    said, *_ = await chat("1 December", save(lost_on="2026-12-01"), use("show_report"))
    assert said == assistant.SHOWN and await is_shown(chat)

    # It has asked already, so another search doesn't bring the question back.
    again = [use("search_found_items", query="bag"), use("show_report")]
    said, *_ = await chat("look again", *again)
    assert said == assistant.SHOWN


async def test_poor_matches_are_followed_by_the_same_question(chat, found):
    found.append({"reference_code": "LF-2026-00001", "summary": "Grey bag"})
    ready = save(english_text="A black bag.", network=DMRC, lost_on="2026-12-01")
    look = use("search_found_items", query="black bag")
    said, items, *_ = await chat("black bag", ready, look, use("show_report"))
    assert (said, items) == (assistant.NO_CLEAR_MATCH, ["LF-2026-00001"])
    assert not await is_shown(chat)

    said, *_ = await chat("yes", use("show_report"))
    assert said == assistant.SHOWN and await is_shown(chat)


async def test_no_leaves_the_report_alone(chat, found):
    ready = save(english_text="A black bag.", network=DMRC, lost_on="2026-12-01")
    await chat("black bag", ready, use("search_found_items", query="black bag"), use("show_report"))
    bye = "No problem. You can come back any time to report it."
    said, *_ = await chat("no", bye)
    assert said == bye and not await is_shown(chat)


async def test_a_question_about_the_cards_is_kept(chat, found):
    found.append({"reference_code": "LF-2026-00001", "summary": "Black bag"})
    said, *_ = await chat("bag", use("search_found_items", query="bag"), "Is this one yours?")
    assert said == "Is this one yours?"


@pytest.mark.parametrize(
    "written",
    [
        "Here's the draft of your report:\n**Item:** Red bag\nIf it's right, send it.",
        "Is it right? Then press **Send my report**.",
    ],
)
async def test_a_report_written_as_a_message_is_replaced(chat, written):
    red_bag = {"english_text": "A red bag.", "network": DMRC}
    said, *_ = await chat("red bag", save(**red_bag), written)
    assert said == "Which day did you lose it?" and not await is_shown(chat)

    said, *_ = await chat("today", save(lost_on=f"{datetime.now(IST).date()}"), written)
    assert said == assistant.SHOWN and await is_shown(chat)


async def test_other_replies_are_kept_when_the_report_could_be_sent(chat):
    ready = {"english_text": "A red bag.", "network": DMRC, "lost_on": "2026-12-01"}
    said, *_ = await chat("red bag", save(**ready), "Open it and press **This is mine**.")
    assert said == "Open it and press This is mine." and not await is_shown(chat)


async def test_a_long_chat_goes_on(chat):
    for n in range(12):
        look = use("get_service_counter", name="rajiv")
        said, _, _, failed = await chat("hm", look, f"Question {n}?")
        assert said == f"Question {n}?" and not failed


async def test_a_model_that_keeps_calling_tools_has_to_answer(chat):
    said, *_ = await chat("bag", *(save(colour=c) for c in "abcd"), "Which network?")
    assert said == "Which network?"
    assert chat.model.choices == ["auto"] * 4 + ["none"]

    # If it calls one anyway, that's a failure, and the draft stands.
    *_, draft, failed = await chat("hm", *(save(colour=c) for c in "efghi"))
    assert failed and draft["colour"] == "h"


async def test_two_calls_at_once_run_one_at_a_time(chat):
    both = save(colour="red")
    both.tool_calls.append(save(brand="Wildcraft").tool_calls[0])
    *_, draft, _ = await chat("red Wildcraft bag", both, save(brand="Wildcraft"), "Where?")
    assert (draft["colour"], draft["brand"]) == ("red", "Wildcraft")


@pytest.mark.parametrize("failure", [RuntimeError("rate limit"), "", 5])
async def test_after_a_failing_or_slow_model_the_same_message_can_be_tried_again(
    chat, monkeypatch, failure
):
    monkeypatch.setattr(get_settings(), "chat_timeout_s", 0.3)
    said, _, draft, failed = await chat("red bag", save(colour="red"), failure)
    assert (said, draft["colour"], failed) == ("", "red", True)
    assert (await assistant.read_chat(chat.graph, chat.id))["failed"]

    said, _, draft, failed = await chat("red bag", "Which network?")
    assert (said, draft["colour"], failed) == ("Which network?", "red", False)
    kept = await assistant.read_chat(chat.graph, chat.id)
    assert [m["text"] for m in kept["messages"]] == ["red bag", "Which network?"]  # said once
    assert not kept["failed"]

    await chat("red bag", "You said that. Which network?")  # answered, so this is a new message
    assert len((await assistant.read_chat(chat.graph, chat.id))["messages"]) == 4


async def test_after_a_failure_they_can_say_something_else(chat):
    await chat("red bag", RuntimeError("down"))
    said, _, _, failed = await chat("a red Wildcraft bag", "Which network?")
    assert said == "Which network?" and not failed
    assert [m.text for m in chat.model.sent[-1][1:]] == ["red bag", "a red Wildcraft bag"]


async def test_a_tool_call_cut_off_before_its_result_is_left_out(chat):
    await chat("my bag", "Which network?")
    cut_off = [HumanMessage("Delhi Metro"), save(network=DMRC)]
    await chat.graph.aupdate_state(chat.config, {"messages": cut_off}, as_node="model")

    said, *_ = await chat("hello?", "Which day?")

    assert said == "Which day?"
    assert [m.text for m in chat.model.sent[-1][1:]] == [
        "my bag", "Which network?", "Delhi Metro", "hello?",
    ]  # fmt: skip


async def test_the_prompt_has_no_unfilled_parts(chat):
    await factories.add(chat.db, factories.operator("Northern Railway, Delhi division"))
    await chat("hi", "What did you lose?")
    prompt = chat.model.sent[0][0].content
    assert f"{DMRC}; Northern Railway, Delhi division." in prompt  # one name, with a comma
    assert "{" not in prompt and f"{datetime.now(IST):%d %B %Y}" in prompt
