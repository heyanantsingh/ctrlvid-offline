from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select, update

from app.api.deps import CurrentUser, SessionDep
from app.core.security import (
    DUMMY_HASH,
    create_access_token,
    verify_password,
)
from app.models import User
from app.schemas.auth import Token, UserRead
from app.services.accounts import delete_account


router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
async def login(
    session: SessionDep,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
) -> Token:
    """Log in with your email in the `username` field."""
    user = await session.scalar(
        select(User).where(User.email == form.username.strip().lower())
    )

    # Argon2 is deliberately slow, so keep it off the event loop.
    password_ok = await run_in_threadpool(
        verify_password,
        form.password,
        user.password_hash if user else DUMMY_HASH,
    )

    if user is None or not password_ok or not user.is_active:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return Token(access_token=create_access_token(user.id, user.token_version))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(session: SessionDep, user: CurrentUser) -> None:
    """Log out on every device."""
    await session.execute(
        update(User)
        .where(User.id == user.id)
        .values(token_version=User.token_version + 1)
    )
    await session.commit()


@router.get("/me")
async def me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(session: SessionDep, user: CurrentUser) -> None:
    """Delete your account and library. This can't be undone."""
    await delete_account(session, user.id)
