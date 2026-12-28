from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.core.security import MIN_PASSWORD_LENGTH
from app.services.api_keys import KeyName
from app.services.transcriber import HindiLetters


class SetupStatus(BaseModel):
    # False until the first account is created.
    has_account: bool


class NewAccount(BaseModel):
    email: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            to_lower=True,
            max_length=320,
            pattern=r"^[^\s@\x00]+@[^\s@\x00]+$",
        ),
    ]
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=1000)


class ApiKeyStatus(BaseModel):
    name: KeyName
    is_set: bool
    # False if it comes from .env, so it can't be removed here.
    is_saved: bool


class ApiKeys(BaseModel):
    keys: list[ApiKeyStatus]
    # What the "ai" key is for: Groq, unless set up differently.
    ai_service: str


class Preferences(BaseModel):
    # Whether new videos get a transcript without asking for it.
    automatic_transcripts: bool
    # The letters Hindi is written in, in transcripts from now on.
    hindi_letters: HindiLetters


class PreferenceChanges(BaseModel):
    """What's left out stays as it is."""

    automatic_transcripts: bool | None = None
    hindi_letters: HindiLetters | None = None


class ApiKeyUpload(BaseModel):
    # Sent as a header, so only plain characters.
    key: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=8,
            max_length=500,
            pattern=r"^[!-~]+$",
        ),
    ]
