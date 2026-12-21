from functools import lru_cache

from dotenv import load_dotenv
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime config comes from the environment (twelve-factor III)."""

    # hide_input_in_errors: a bad setting must not print the other values, keys included, to logs.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    chat_model: str = "groq:openai/gpt-oss-120b"
    chat_temperature: float = 0.2
    chat_timeout_s: float = 30  # a hung call fails fast; callers fall back or retry
    # "fastembed:<model>" runs locally with no API key; other values go to init_embeddings.
    embedding_model: str = "fastembed:BAAI/bge-small-en-v1.5"

    # psycopg 3 driver; used async by SQLAlchemy and the vector store
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/app"
    database_echo: bool = False  # log every SQL statement
    redis_url: str = "redis://localhost:6379"
    enable_docs: bool = True  # serve /docs, /redoc and /openapi.json; turn off in production

    checkpointer: str = "memory"  # "memory" | "postgres"

    # Comma-separated Fernet keys: the first encrypts, all are tried when decrypting (core.crypto).
    # Required, so a missing key stops the app at startup instead of at the first encryption.
    recovery_encryption_keys: SecretStr = Field(min_length=1)

    # Staff-only item photos (core.lostfound.photos). A relative file: path is from the repo root.
    recovery_photo_store: str = "file:data/photos"
    recovery_photo_max_px: int = 1600  # long side after resizing
    recovery_photo_max_count: int = 3
    recovery_photo_max_mb: int = 10  # per photo, before resizing
    recovery_idempotency_ttl_hours: int = 24  # how long a repeated upload returns the same item

    # The supervisor `make seed` creates, which needs the password. They sign in with the email,
    # cover every operator and create the counter staff.
    recovery_supervisor_email: str = "supervisor@example.com"
    recovery_supervisor_password: SecretStr = SecretStr("")

    recovery_staff_session_hours: int = 12
    recovery_staff_login_max_tries: int = 10  # wrong passwords, per username and address
    recovery_staff_login_wait_minutes: int = 15  # from the first wrong one
    recovery_staff_logins_per_ip_hour: int = 100  # right or wrong, any username
    recovery_public_session_days: int = 30
    recovery_login_code_ttl_minutes: int = 10
    recovery_login_code_max_tries: int = 5  # wrong codes before the code stops working
    recovery_login_codes_per_email_hour: int = 3
    recovery_login_codes_per_ip_hour: int = 100  # many phones can share one address
    # smtp://user:password@host:587 or smtps://...:465. Unset: emails go to the log.
    recovery_smtp_url: SecretStr = SecretStr("")
    # Development only: with no SMTP server, write emails (sign-in codes too) to the log.
    recovery_log_emails: bool = False
    recovery_mail_from: str = "Lost and found <no-reply@localhost>"
    recovery_web_url: str = "http://localhost:3000"  # the website's address, for links in emails

    # Photo intake: a model that takes up to 3 images with JSON mode (section 7).
    recovery_vision_model: str = "groq:qwen/qwen3.8-27b"
    recovery_vision_timeout_s: float = 30

    recovery_search_candidates: int = 20  # taken from each of the vector and keyword lists
    recovery_rrf_k: int = 60  # reciprocal rank fusion constant
    # Vector hits below this aren't shown. Tuned with `make searches`: lower shows unrelated items
    # when nothing fits, higher starts to lose right ones. Another embedding model needs its own.
    recovery_search_min_similarity: float = 0.66
    # Searches and item pages together, per internet address. Many phones can share one.
    recovery_search_per_ip_minute: int = 200
    recovery_search_per_ip_hour: int = 2000
    recovery_sweeper_stale_minutes: int = 10  # how long a record waits before it's re-queued

    # Transfers between counters (flow 6.5)
    recovery_transfer_overdue_hours: int = 72  # then the item leaves search and can't be cancelled
    recovery_transfer_hold_for_collection_hours: int = 48  # a claimant told to come keeps it here

    # Claim limits (section 16)
    recovery_max_attempts_per_item: int = 2  # rejected, withdrawn or expired claims per account
    recovery_claims_before_pause: int = 5  # answered online claims since the last resume
    recovery_flag_claims_in_7_days: int = 3  # failed claims on different items flag the account
    recovery_claim_answer_days: int = 7  # then an unanswered claim closes as expired_unanswered
    recovery_claim_collect_days: int = 14  # from ready_for_collection_at, then expired_no_show
    recovery_claim_answer_reminder_day: int = 5  # of the answer days
    recovery_claim_collect_reminder_day: int = 10  # of the collect days

    # Lost reports, per account (flow 6.3)
    recovery_max_open_reports: int = 3
    recovery_max_new_reports_7_days: int = 5  # withdrawn and expired ones count too
    recovery_report_expiry_warning_days: int = 3  # also how early a report can be renewed

    # Report assistant chats started per day, in Indian time (section 9)
    recovery_assistant_conversations_per_day: int = 3  # per account, or per browser if signed out
    recovery_assistant_conversations_per_ip_day: int = 50  # signed out; below the total
    recovery_anonymous_conversations_per_day_total: int = 200  # all signed-out visitors together

    # Per chat. Saving to the draft doesn't count as a tool call; searches and counter lookups do
    recovery_assistant_max_questions: int = 5
    recovery_assistant_max_tool_calls: int = 6
    recovery_assistant_timeout_s: float = 60  # model time, all replies together

    # Matching found items with lost reports (section 8)
    recovery_match_check_top_n: int = 10  # candidates sent to the model, one call each
    recovery_match_days_before_lost: int = 1  # the date lost is only a best guess

    # Days personal data is kept (section 16). At least 1, so a typo can't delete it all tonight.
    # Photos and collector details have their periods on each operator, in transit_operators.
    recovery_closed_report_retention_days: int = Field(90, ge=1)  # a closed report's text
    recovery_unconfirmed_note_days: int = Field(7, ge=1)  # the staff note on a draft
    recovery_assistant_retention_days: int = Field(30, ge=1)  # a chat, from its last message
    recovery_notification_retention_days: int = Field(180, ge=1)
    recovery_access_ip_retention_days: int = Field(180, ge=1)  # in the log of staff views

    # Langfuse tracing turns on when both keys are set.
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"
    langfuse_environment: str | None = None  # e.g. "development", "production"

    @property
    def psycopg_url(self) -> str:
        """Plain libpq URL for psycopg / LangGraph's Postgres checkpointer."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://")


@lru_cache
def get_settings() -> Settings:
    # Provider SDKs (Groq, Anthropic, ...) read their API keys from the process environment,
    # not from Settings, so export .env there too. Variables already set win, as in Settings.
    load_dotenv(".env", override=False)
    return Settings()  # pyright: ignore[reportCallIssue]  # the fields come from env vars
