import contextlib
import os
import secrets
import tempfile
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import (
    BaseSettings,
    JsonConfigSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)
from sqlalchemy.engine import URL


PROJECT_ROOT = Path(__file__).resolve().parents[3]
# What the app itself saves outside the database.
DATA_DIR = Path(os.environ.get("DATA_DIR") or PROJECT_ROOT / ".data")
# Keys added on the Settings page (services/api_keys.py).
KEYS_FILE = DATA_DIR / "keys.json"
# Made on the first start, unless .env has one.
SECRET_KEY_FILE = DATA_DIR / "secret_key"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CtrlVid"
    app_env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    postgres_user: str = "ctrlvid"
    postgres_password: str = Field(validation_alias="POSTGRES_PASSWORD")
    postgres_db: str = "ctrlvid"
    database_host: str = "localhost"
    database_port: int = 5434

    youtube_api_key: str | None = None
    videos_per_channel: int = Field(default=200, ge=1)
    # How often saved channels are checked for new videos. 0 turns it off.
    sync_interval_hours: int = Field(default=24, ge=0)

    # The service that answers questions. Any that offers OpenAI's chat
    # completions format will do.
    ai_api_key: str | None = None
    ai_base_url: str = "https://api.groq.com/openai/v1"
    ai_model: str = "openai/gpt-oss-120b"
    # How long the model thinks first. Empty for models without the option.
    ai_reasoning_effort: str = "low"

    # Writes transcripts, and answers when the service above has reached its
    # limit or has no key.
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    # Writes transcripts while the one above is too busy or at its limit.
    # Empty to wait instead.
    gemini_backup_model: str = "gemini-3.1-flash-lite"

    # Signs logins.
    secret_key: str = Field(default="", min_length=32, validate_default=True)
    access_token_minutes: int = 60 * 24

    @field_validator("secret_key", mode="before")
    @classmethod
    def make_secret_key(cls, value: str) -> str:
        return value or _saved_secret_key()

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Earlier ones win, so a key added in the app replaces .env's."""
        return (
            init_settings,
            JsonConfigSettingsSource(settings_cls, json_file=KEYS_FILE),
            env_settings,
            dotenv_settings,
        )

    @property
    def database_url(self) -> str:
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.database_host,
            port=self.database_port,
            database=self.postgres_db,
        ).render_as_string(hide_password=False)


def _saved_secret_key() -> str:
    if not SECRET_KEY_FILE.exists():
        SECRET_KEY_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Only this app may read what mkstemp() makes.
        handle, partial = tempfile.mkstemp(dir=SECRET_KEY_FILE.parent)

        with os.fdopen(handle, "w") as file:
            file.write(secrets.token_hex(32))

        # If another process was first, use the key it made.
        with contextlib.suppress(FileExistsError):
            os.link(partial, SECRET_KEY_FILE)
        os.unlink(partial)

    return SECRET_KEY_FILE.read_text().strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
