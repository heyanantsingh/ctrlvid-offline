import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Annotated

import httpx
import jwt
import numpy as np
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import read_access_token
from app.models import User
from app.services.ai_client import AIClient
from app.services.embeddings import ModelMissingError, embed_query
from app.services.youtube_api import YouTubeAPIClient
from app.services.youtube_titles import YouTubeTitles


logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

SessionDep = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(
    session: SessionDep,
    token: Annotated[str, Depends(oauth2_scheme)],
) -> User:
    user = None

    try:
        user_id, token_version = read_access_token(token)
    except jwt.InvalidTokenError:
        pass
    else:
        user = await session.get(User, user_id)

        # Logging out raises token_version, which voids older tokens.
        if user and (
            not user.is_active or user.token_version != token_version
        ):
            user = None

    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_youtube_client() -> AsyncGenerator[YouTubeAPIClient, None]:
    async with YouTubeAPIClient() as client:
        yield client


YouTubeDep = Annotated[YouTubeAPIClient, Depends(get_youtube_client)]


async def get_optional_youtube_client() -> AsyncGenerator[
    YouTubeAPIClient | None, None
]:
    """Nothing if there's no key, for what can be done without."""
    if not settings.youtube_api_key:
        yield None
        return

    async with YouTubeAPIClient() as client:
        yield client


OptionalYouTubeDep = Annotated[
    YouTubeAPIClient | None, Depends(get_optional_youtube_client)
]


async def get_titles() -> AsyncGenerator[YouTubeTitles, None]:
    async with httpx.AsyncClient(timeout=20) as http:
        yield YouTubeTitles(http)


TitlesDep = Annotated[YouTubeTitles, Depends(get_titles)]


async def get_ai_client() -> AsyncGenerator[AIClient, None]:
    async with AIClient() as client:
        yield client


AIDep = Annotated[AIClient, Depends(get_ai_client)]


async def _embed_query(query: str) -> np.ndarray | None:
    """Return the query's vector, or None if the model can't be used."""
    try:
        return await asyncio.to_thread(embed_query, query)
    except ModelMissingError:
        return None
    except Exception:
        # Matching words still works, so don't fail the whole search.
        logger.exception("Could not embed a search query")
        return None


def get_query_embedder() -> Callable[[str], Awaitable[np.ndarray | None]]:
    return _embed_query


QueryEmbedderDep = Annotated[
    Callable[[str], Awaitable[np.ndarray | None]],
    Depends(get_query_embedder),
]
