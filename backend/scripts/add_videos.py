"""Add videos from a text file to an account's video library.

Usage, from backend/:
    python -m scripts.add_videos you@example.com [links.txt]

The file holds one link or video ID per line; " #" starts a comment.
Without a file, the starter videos are added. Safe to run again.
"""

import argparse
import asyncio
from pathlib import Path

from sqlalchemy import select

from app.core.database import AsyncSessionLocal, close_db
from app.models import User
from app.services.video_importer import import_videos
from app.services.youtube_api import YouTubeAPIClient, YouTubeAPIError
from app.services.youtube_urls import split_valid_video_ids


STARTER_VIDEOS = Path(__file__).with_name("starter_videos.txt")


def read_links(path: Path) -> list[str]:
    # Only " #" is a comment: a "#" inside a link is part of the link.
    lines = (
        f" {line}".split(" #")[0].strip()
        for line in path.read_text(encoding="utf-8").splitlines()
    )
    return [line for line in lines if line]


async def add_videos(email: str, links: list[str]) -> None:
    video_ids, invalid = split_valid_video_ids(links)

    try:
        async with AsyncSessionLocal() as session:
            user_id = await session.scalar(
                select(User.id).where(User.email == email)
            )

            if user_id is None:
                raise SystemExit(
                    f"No account for {email}. Create it first:\n"
                    f"  python -m scripts.create_user {email}"
                )

            async with YouTubeAPIClient() as client:
                result = await import_videos(
                    session, client, user_id, video_ids
                )

            await session.commit()
    except YouTubeAPIError as error:
        raise SystemExit(f"YouTube error, nothing saved: {error}") from None
    finally:
        await close_db()

    print(f"Added {len(result.added_ids)} videos.")
    print(f"Already saved: {len(result.already_saved_ids)}")

    skipped = result.unavailable_ids + result.channel_unresolved_ids + invalid
    if skipped:
        print("Skipped:", ", ".join(skipped))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("email")
    parser.add_argument("file", nargs="?", type=Path, default=STARTER_VIDEOS)
    args = parser.parse_args()

    if not args.file.is_file():
        parser.error(f"file not found: {args.file}")

    asyncio.run(add_videos(args.email.strip().lower(), read_links(args.file)))


if __name__ == "__main__":
    main()
