async def test_health(client):
    assert (await client.get("/health")).json() == {"status": "ok"}


def test_docs_can_be_disabled(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from core.config import Settings

    monkeypatch.setattr(main, "get_settings", lambda: Settings(_env_file=None, enable_docs=False))  # pyright: ignore[reportCallIssue]  # the other fields come from env vars
    c = TestClient(main.create_app())
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(path).status_code == 404


def test_settings_export_dotenv_for_provider_sdks(tmp_path, monkeypatch):
    """Provider SDKs read keys like GROQ_API_KEY from os.environ, so .env must reach it."""
    import os

    from core.config import get_settings

    (tmp_path / ".env").write_text("E2E_FAKE_PROVIDER_KEY=from-dotenv\nCHAT_MODEL=x:y\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("E2E_FAKE_PROVIDER_KEY", raising=False)
    monkeypatch.setenv("CHAT_MODEL", "from-shell:wins")
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert os.environ["E2E_FAKE_PROVIDER_KEY"] == "from-dotenv"
        assert settings.chat_model == "from-shell:wins"
    finally:
        monkeypatch.delenv("E2E_FAKE_PROVIDER_KEY", raising=False)
        get_settings.cache_clear()
