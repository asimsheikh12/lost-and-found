import pytest
from cryptography.fernet import Fernet, InvalidToken

from core import crypto
from core.config import Settings, get_settings


@pytest.fixture
def use_keys(monkeypatch):
    def use(*keys: bytes) -> None:
        monkeypatch.setenv("RECOVERY_ENCRYPTION_KEYS", ",".join(k.decode() for k in keys))
        get_settings.cache_clear()
        crypto._fernet.cache_clear()

    yield use
    get_settings.cache_clear()
    crypto._fernet.cache_clear()


def test_round_trip_and_no_plain_text(use_keys):
    use_keys(Fernet.generate_key())
    token = crypto.encrypt("Ramesh Kumar")
    assert b"Ramesh" not in token
    assert crypto.decrypt(token) == "Ramesh Kumar"


def test_rotation_keeps_old_values_readable(use_keys):
    old, new = Fernet.generate_key(), Fernet.generate_key()
    use_keys(old)
    before = crypto.encrypt("4321")

    use_keys(new, old)  # rotation: the new key goes first
    after = crypto.encrypt("4321")
    assert crypto.decrypt(before) == crypto.decrypt(after) == "4321"

    use_keys(old)  # new values are written with the new key only
    with pytest.raises(InvalidToken):
        crypto.decrypt(after)


def test_an_empty_key_setting_is_refused():
    with pytest.raises(ValueError, match="recovery_encryption_keys"):
        Settings(_env_file=None, recovery_encryption_keys="")  # pyright: ignore[reportCallIssue]  # the other fields come from env vars


def test_setting_errors_do_not_print_other_values(monkeypatch):
    # A missing field makes pydantic quote every input value, secrets included.
    monkeypatch.delenv("RECOVERY_ENCRYPTION_KEYS")
    with pytest.raises(ValueError) as error:
        Settings(_env_file=None, langfuse_secret_key="sk-lf-secret")  # pyright: ignore[reportCallIssue]  # the other fields come from env vars
    assert "recovery_encryption_keys" in str(error.value)
    assert "sk-lf-secret" not in str(error.value)
