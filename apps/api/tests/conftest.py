from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def client(monkeypatch):
    """App with no Redis and no model, so tests need no keys or services."""

    @asynccontextmanager
    async def fake_resources(app):
        app.state.queue = None
        yield

    monkeypatch.setattr(main, "lifespan_resources", fake_resources)
    with TestClient(main.create_app()) as c:
        yield c
