"""Create an account, or reset its password if it already exists.

Usage, from backend/:  python -m scripts.create_user you@example.com
"""

import argparse
import asyncio
import getpass

from sqlalchemy import select

from app.core.database import AsyncSessionLocal, close_db
from app.core.security import MIN_PASSWORD_LENGTH, hash_password
from app.models import User


async def save_user(email: str, password: str) -> str:
    try:
        async with AsyncSessionLocal() as session:
            user = await session.scalar(
                select(User).where(User.email == email)
            )

            if user:
                user.password_hash = hash_password(password)
                user.token_version += 1
                message = f"Password reset for {email}."
            else:
                session.add(
                    User(email=email, password_hash=hash_password(password))
                )
                message = f"Account created for {email}."

            await session.commit()
            return message
    finally:
        await close_db()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("email")
    email = parser.parse_args().email.strip().lower()

    if "@" not in email:
        parser.error("that is not an email address")

    password = getpass.getpass("Password: ")

    if len(password) < MIN_PASSWORD_LENGTH:
        parser.error(f"use at least {MIN_PASSWORD_LENGTH} characters")

    if getpass.getpass("Repeat password: ") != password:
        parser.error("the passwords do not match")

    print(asyncio.run(save_user(email, password)))


if __name__ == "__main__":
    main()
