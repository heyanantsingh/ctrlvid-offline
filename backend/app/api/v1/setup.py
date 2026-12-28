from collections.abc import AsyncGenerator
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, SessionDep
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models import User
from app.schemas.auth import Token
from app.schemas.setup import (
    ApiKeys,
    ApiKeyStatus,
    ApiKeyUpload,
    NewAccount,
    PreferenceChanges,
    Preferences,
    SetupStatus,
)
from app.services.ai_client import service_name
from app.services.api_keys import (
    FIELDS,
    KeyName,
    KeyProblem,
    check_key,
    is_saved,
    is_set,
    remove_key,
    save_key,
)
from app.services.import_jobs import resume_paused_imports
from app.services.transcript_jobs import resume_all


router = APIRouter(prefix="/setup", tags=["setup"])


async def get_http() -> AsyncGenerator[httpx.AsyncClient, None]:
    async with httpx.AsyncClient(timeout=20) as http:
        yield http


HttpDep = Annotated[httpx.AsyncClient, Depends(get_http)]


async def _has_account(session: AsyncSession) -> bool:
    return await session.scalar(select(User.id).limit(1)) is not None


@router.get("")
async def setup_status(session: SessionDep) -> SetupStatus:
    """Whether CtrlVid has been set up. Works without logging in."""
    return SetupStatus(has_account=await _has_account(session))


@router.post("/account", status_code=status.HTTP_201_CREATED)
async def create_first_account(
    body: NewAccount, session: SessionDep
) -> Token:
    """Create the first account, and log in. There's no second one this way."""
    # Argon2 is deliberately slow, so keep it off the event loop.
    password_hash = await run_in_threadpool(hash_password, body.password)

    # Of two people doing this at once, the second has to wait and look.
    await session.execute(
        text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
    )

    if await _has_account(session):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "There's an account already. Log in."
        )

    user = User(email=body.email, password_hash=password_hash)
    session.add(user)
    await session.flush()
    token = create_access_token(user.id, user.token_version)
    await session.commit()
    return Token(access_token=token)


@router.get("/keys")
async def read_keys(user: CurrentUser) -> ApiKeys:
    """Which keys there are. Never the keys themselves."""
    return ApiKeys(
        keys=[
            ApiKeyStatus(name=name, is_set=is_set(name), is_saved=is_saved(name))
            for name in FIELDS
        ],
        ai_service=service_name(settings.ai_base_url),
    )


@router.put("/keys/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def add_key(
    name: KeyName,
    body: ApiKeyUpload,
    session: SessionDep,
    user: CurrentUser,
    http: HttpDep,
) -> None:
    """Check a key and use it from now on, for everyone on this server."""
    try:
        await check_key(name, body.key, http)
    except KeyProblem as problem:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, str(problem)
        ) from problem

    save_key(name, body.key)

    # What waited for the old key's limit, or for a right one, can go on.
    if name == "youtube":
        await resume_paused_imports(session)
    elif name == "gemini":
        await resume_all(session)
    await session.commit()


@router.delete("/keys/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def forget_key(name: KeyName, user: CurrentUser) -> None:
    """Remove a key added here. One in .env stays."""
    remove_key(name)


@router.get("/preferences")
async def read_preferences(user: CurrentUser) -> Preferences:
    return Preferences(
        automatic_transcripts=user.automatic_transcripts,
        hindi_letters=user.hindi_letters,
    )


@router.patch("/preferences", status_code=status.HTTP_204_NO_CONTENT)
async def change_preferences(
    body: PreferenceChanges, session: SessionDep, user: CurrentUser
) -> None:
    """Only for your own videos, and those added from now on."""
    for name, value in body.model_dump(exclude_none=True).items():
        setattr(user, name, value)
    await session.commit()
