import uuid

from pydantic import BaseModel


class ConversationStarted(BaseModel):
    id: uuid.UUID
