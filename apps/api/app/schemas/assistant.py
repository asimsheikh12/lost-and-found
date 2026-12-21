import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.schemas.items import ItemSummary
from core.lostfound.assistant import ReportDraft


class ConversationStarted(BaseModel):
    id: uuid.UUID


class PassengerMessage(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class ChatEvent(BaseModel):
    """One piece of a streamed reply: some text, the cards of a search, or last, the draft."""

    text: str = ""
    items: list[ItemSummary] = []
    draft: ReportDraft | None = None  # only on the last event
    ready: bool = False  # show the draft as a finished report they can send
    failed: bool = False  # the model couldn't answer; sending the same text tries again


class ChatMessage(BaseModel):
    role: Literal["passenger", "assistant"]
    text: str
    items: list[ItemSummary] = []


class Conversation(BaseModel):
    messages: list[ChatMessage]
    draft: ReportDraft
    ready: bool
    failed: bool  # the last message has no answer yet
