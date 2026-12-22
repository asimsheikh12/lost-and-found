import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from functools import partial

import langfuse
import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr

from core import tracing
from core.config import Settings, get_settings
from core.lostfound import assistant, intake, judging, matching, questions, reports
from core.tracing import get_tracing_callbacks, private_step
from tests import factories
from tests.test_assistant import Script, save


@pytest.fixture
def forget_client():
    tracing._client.cache_clear()
    get_tracing_callbacks.cache_clear()
    yield
    tracing._client.cache_clear()
    get_tracing_callbacks.cache_clear()


@pytest.fixture
def sent(monkeypatch, forget_client):
    """sent() returns the spans Langfuse would get, in the order they ended."""
    settings = get_settings().model_copy(
        update={
            "langfuse_public_key": f"pk-{uuid.uuid4()}",  # the SDK keeps one client per key
            "langfuse_secret_key": SecretStr("sk-test"),
        }
    )
    exporter = InMemorySpanExporter()
    monkeypatch.setattr(tracing, "get_settings", lambda: settings)
    monkeypatch.setattr(langfuse, "Langfuse", partial(langfuse.Langfuse, span_exporter=exporter))

    def spans():
        client = tracing._client()
        assert client
        client.flush()
        return exporter.get_finished_spans()

    yield spans
    tracing.shutdown_tracing()


def attribute(span, name):
    return span.attributes.get(f"langfuse.observation.{name}")


def everything(spans) -> str:
    return "".join(s.to_json() for s in spans)


def reply_with(text):
    return AIMessage(
        text if isinstance(text, str) else json.dumps(text),
        usage_metadata={"input_tokens": 70, "output_tokens": 7, "total_tokens": 77},
        response_metadata={"model_name": "some-model"},
    )


def use_model(monkeypatch, module, *answers, name="get_chat_model"):
    model = Script(answers=[reply_with(a) for a in answers], sent=[], choices=[])
    monkeypatch.setattr(module, name, lambda: model)


def test_tracing_off_without_keys(monkeypatch, forget_client):
    monkeypatch.setattr("core.tracing.get_settings", lambda: Settings(_env_file=None))  # pyright: ignore[reportCallIssue]  # the other fields come from env vars
    assert get_tracing_callbacks() == []
    with private_step("anything", "generation") as record:
        record(AIMessage("hi"))


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("mail asha.v+x@example.co.in now", "mail [email] now"),
        ("call +91 98765 43210", "call +[number]"),
        ("Aadhaar 1234-5678-9012.", "Aadhaar [number]."),
        ("lost 2026-12-21 10:30, bag 4821", "lost 2026-12-21 10:30, bag 4821"),
        ('{"score": 0.12345678901234}', '{"score": 0.12345678901234}'),
        ('{"a": ["x\\n9876543210"], "b": 9876543210}', '{"a": ["x\\n[number]"], "b": "[number]"}'),
        ('"\\u09649876543210"', '"।[number]"'),  # the escape's own digits touch the number
        ("9876543210", '"[number]"'),
        ('{"tool_call_id": "9876543210"}', '{"tool_call_id": "9876543210"}'),
    ],
)
def test_mask(text, masked):
    assert tracing._mask_attribute(text) == masked


async def test_report_extraction_is_traced_in_full_but_masked(monkeypatch, sent):
    use_model(monkeypatch, reports, {"english_text": "A red bag. Mail asha@example.com"})
    await reports._ask_model("laal bag, call 98765 43210")

    [span] = sent()
    assert span.name == "extract-lost-report"
    assert attribute(span, "type") == "generation"
    assert "laal bag" in attribute(span, "input") and "[number]" in attribute(span, "input")
    assert "A red bag" in attribute(span, "output")
    assert json.loads(attribute(span, "usage_details"))["input"] == 70
    assert "asha@" not in everything([span]) and "43210" not in everything([span])


async def test_each_assistant_reply_is_one_trace_in_the_chats_session(
    monkeypatch, sent, db_session
):
    await factories.add(db_session, factories.operator())

    @asynccontextmanager
    async def sessions():
        yield db_session

    graph, chat_id = assistant.build_assistant(InMemorySaver()), uuid.uuid4()
    use_model(monkeypatch, assistant, "")
    model = assistant.get_chat_model()
    for text, answers in [
        ("I lost my bag", [save(english_text="A bag."), "What colour is it?"]),
        ("Blue", ["Where did you lose it?"]),
    ]:
        model.answers[:] = answers  # pyright: ignore[reportAttributeAccessIssue]
        async for _ in assistant.reply(graph, chat_id, text, sessions):
            pass

    spans = sent()
    roots = [s for s in spans if s.parent is None]
    assert [s.name for s in roots] == ["answer-passenger"] * 2
    assert {s.attributes["session.id"] for s in spans} == {str(chat_id)}
    types = {s.name: attribute(s, "type") for s in spans}
    assert types["write-reply"] == "generation" and types["update_report_draft"] == "tool"
    assert [(attribute(s, "input"), attribute(s, "output")) for s in roots] == [
        ("I lost my bag", "What colour is it?"),
        ("Blue", "Where did you lose it?"),
    ]
    assert {s.context.trace_id for s in spans} == {s.context.trace_id for s in roots}


async def test_a_failed_reply_is_marked_with_only_the_error_type(monkeypatch, sent, db_session):
    @asynccontextmanager
    async def sessions():
        yield db_session

    use_model(monkeypatch, assistant, "")
    assistant.get_chat_model().answers[:] = [RuntimeError("quota")]  # pyright: ignore[reportAttributeAccessIssue]
    graph = assistant.build_assistant(InMemorySaver())
    events = [e async for e in assistant.reply(graph, uuid.uuid4(), "Hi", sessions)]

    assert [set(e) for e in events] == [{"draft", "ready", "failed"}]  # the type isn't sent on
    [root] = [s for s in sent() if s.parent is None]
    assert attribute(root, "level") == "ERROR"
    assert attribute(root, "status_message") == "RuntimeError"


SECRET = "Zorbexin initials"


async def private_calls(monkeypatch, db_session, answer):
    """Every step that sees hidden details, each getting `answer(good one)` from the model."""
    use_model(monkeypatch, questions, answer({"questions": [f"Is it {SECRET}?"]}))
    await questions._ask("verify_questions", SECRET, questions._Questions)

    use_model(
        monkeypatch, judging, answer({"verdicts": [{"reason": SECRET, "verdict": "correct"}]})
    )
    await judging._ask_model([("What's inside?", SECRET, SECRET)])

    op = await factories.add(db_session, factories.operator())
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))
    item = await factories.add(db_session, factories.held_item(counter, staff))
    report = matching.LostReport(id=uuid.uuid4(), search_text="a bag")
    use_model(monkeypatch, matching, answer({"reason": SECRET, "verdict": "same"}))
    await matching._ask_model(matching._Pair(item, report, 0, SECRET))

    draft = {
        "category_slug": "bag",
        "colour": "black",
        "public_summary": "A bag",
        "hidden_details": [{"detail_kind": "contents", "value": SECRET}],
        "category_confidence": 1,
        "colour_confidence": 1,
    }
    use_model(monkeypatch, intake, answer(draft), name="get_vision_model")
    await intake._ask_model([b"photo bytes"], SECRET)


async def test_private_steps_send_counts_and_no_text(monkeypatch, sent, db_session):
    await private_calls(monkeypatch, db_session, lambda good: good)

    spans = sent()
    names = ["verify-questions", "judge-answers", "check-match", "describe-photos"]
    assert [s.name for s in spans] == names
    for s in spans:
        assert attribute(s, "type") == "generation"
        assert attribute(s, "model.name") == "some-model"
        assert json.loads(attribute(s, "usage_details"))["total"] == 77
        assert attribute(s, "input") is None and attribute(s, "output") is None
    assert "Zorbexin" not in everything(spans)


async def test_a_failed_private_step_sends_only_the_error_type(monkeypatch, sent):
    # A ValidationError's message quotes the answer, and spans record messages by default.
    use_model(monkeypatch, questions, {"questions": SECRET})
    with pytest.raises(ValueError, match="Zorbexin"):
        with private_step("prepare-questions", item_id="i1"):
            await questions._ask("verify_questions", SECRET, questions._Questions)

    inner, outer = sent()
    assert inner.parent.span_id == outer.context.span_id
    for s in (inner, outer):
        assert attribute(s, "level") == "ERROR"
        assert attribute(s, "status_message") == "ValidationError"
    assert "Zorbexin" not in everything([inner, outer])


async def test_replies_at_the_same_time_get_their_own_traces(monkeypatch, sent):
    use_model(monkeypatch, reports, *[{"english_text": "A bag."}] * 5)
    await asyncio.gather(*(reports._ask_model("bag") for _ in range(5)))
    assert len({s.context.trace_id for s in sent()}) == 5
