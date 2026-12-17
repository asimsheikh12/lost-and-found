import uuid
from datetime import datetime

from pydantic import BaseModel


class Alert(BaseModel):
    """One alert on /me."""

    id: uuid.UUID
    title: str
    body: str
    link: str  # a path on the website
    created_at: datetime
    is_read: bool
